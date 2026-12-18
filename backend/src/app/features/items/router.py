"""The routes of items, under `/api/orgs/{organization_id}/items` (C03, ADR-0054).

Each goes through the organization context, so a non-member gets the `404` of every route under
the organization, then asks `can()` again in its own unit of work with the membership read
afresh (ADR-0045). An item is found only inside the organization of the path: another
organization's item is a `404`, never a `403`. Instants are written by the shared serializer
(ADR-0063), and `version` is read-only: the client never sends it.
"""

import uuid
from typing import Annotated, Any, assert_never

from fastapi import Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.core.clock import format_instant, utc_now
from app.core.conditional import NoIfMatch, etag_of, parse_if_match
from app.core.contract_route import api_router
from app.core.current_session import NO_STORE
from app.core.pagination import (
    clamp_page_size,
    context_hash,
    decode_cursor,
    encode_cursor,
)
from app.core.problem_codes import (
    FIELD_INVALID,
    FIELD_INVALID_FORMAT,
    FORBIDDEN,
    IDEMPOTENCY_KEY_IN_PROGRESS,
    IDEMPOTENCY_KEY_REUSED,
    NOT_FOUND,
    PRECONDITION_FAILED,
    PRECONDITION_REQUIRED,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, build_problem_response, problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import engine_of, unit_of_work
from app.features.items.attachments import delete_item_with_attachments
from app.features.items.models import DESCRIPTION_MAX_LENGTH, TITLE_MAX_LENGTH
from app.features.items.service import (
    ItemEdit,
    ItemSort,
    NewItem,
    StoredItem,
    create_item,
    list_items,
    position_of,
    read_item,
    update_item,
)
from app.platform.idempotency.api import (
    Claimed,
    ClaimOutcome,
    InProgress,
    KeyReused,
    Replay,
    StoredResponse,
    claim,
    fingerprint_of,
    store_response,
)
from app.platform.organizations.api import (
    Action,
    OrganizationContext,
    can,
    find_organization_context,
    lock_role_for_write,
    require_organization_context,
)

# No release flag: every route needs a session and a membership, and an account exists only through
# sign-up, which is behind the flag `sign_up`. Only the routes that write lock the membership; the
# reads, like the activity page's, take the plain check.
router = api_router()

# A cursor of the title order holds a title of up to 200 characters, each at worst escaped to six
# bytes in the JSON, beside about 130 bytes of other fields; base64 makes four characters of three
# bytes.
MAX_CURSOR_LENGTH = -(-(130 + 6 * TITLE_MAX_LENGTH) // 3) * 4
LIST_ENDPOINT = "items_list"
Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

# A title is what a person typed, without the spaces around it, and never empty.
# PostgreSQL text cannot hold a NUL character: it is refused as a bad value, not left to fail at
# the write.
NO_NUL = r"^[^\x00]*$"
ItemTitle = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=TITLE_MAX_LENGTH, pattern=NO_NUL
    ),
]
ItemDescription = Annotated[
    str, StringConstraints(max_length=DESCRIPTION_MAX_LENGTH, pattern=NO_NUL)
]


class ItemCreation(BaseModel):
    """What a person gives to create an item."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: ItemTitle
    description: ItemDescription | None = None


def _without_defaults(schema: dict[str, Any]) -> None:
    """Drop the `default` Pydantic writes for an optional field: a left-out field is unchanged."""
    for property_schema in schema.get("properties", {}).values():
        property_schema.pop("default", None)


class ItemChange(BaseModel):
    """A request to change an item: only the fields named, merged as RFC 7396 says (ADR-0062).

    Every field is nullable and has no default, so the published schema promises no value for a
    field that is left out: what is left out is not changed, which `model_fields_set` tells. A
    `null` clears the description; the title is required, so the validator refuses it (the `422`
    comes from a validator, not from the type). `version` is not a field: it is the `If-Match`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", json_schema_extra=_without_defaults)

    title: ItemTitle | None = None
    description: ItemDescription | None = None

    @field_validator("title")
    @classmethod
    def _title_is_not_cleared(cls, value: object) -> object:
        if value is None:
            message = "the title cannot be cleared"
            raise ValueError(message)
        return value

    def named(self) -> dict[str, Any]:
        """The fields the request names, a `None` being a clearing."""
        return self.model_dump(exclude_unset=True)


class ItemResponse(BaseModel):
    """An item as the caller sees it."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    title: str
    description: str | None
    # The account that created it, who is not necessarily who may change it.
    created_by: uuid.UUID
    created_at: Instant
    updated_at: Instant
    # Read-only: added by every update, to send back when editing (ADR-0067).
    version: int


class ItemListQuery(BaseModel):
    """The query of the list: the page, its size and the order, each declared (ADR-0060, 0061)."""

    model_config = ConfigDict(frozen=True)

    cursor: str | None = Field(
        default=None,
        max_length=MAX_CURSOR_LENGTH,
        description="The `next_cursor` of the previous page.",
    )
    limit: int | None = Field(
        default=None,
        description="The page size: 50 by default, 100 at most; a larger one is capped.",
    )
    sort: ItemSort = Field(
        default=ItemSort.NEWEST,
        description="The order: newest first by default; a cursor holds for one order.",
    )


class ItemPage(BaseModel):
    """A page of items in the order asked, and the cursor of the next page when there is one."""

    model_config = ConfigDict(frozen=True)

    items: list[ItemResponse]
    next_cursor: str | None


def _item(stored: StoredItem) -> ItemResponse:
    return ItemResponse(
        id=stored.id,
        title=stored.title,
        description=stored.description,
        created_by=stored.created_by,
        created_at=format_instant(stored.created_at),
        updated_at=format_instant(stored.updated_at),
        version=stored.version,
    )


def _next_cursor(items: list[StoredItem], limit: int, sort: ItemSort, binding: str) -> str | None:
    """The cursor after the last item of the page, only when the query found more than a page."""
    if len(items) <= limit:
        return None
    return encode_cursor(position_of(items[limit - 1], sort), binding)


_PRIVATE = {"Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}}}
_VERSIONED = {
    **_PRIVATE,
    "ETag": {
        "description": "The version of the item, a quoted tag; sent back in `If-Match`.",
        "schema": {"type": "string"},
    },
}
IdempotencyKeyHeader = Annotated[
    str | None,
    Header(
        description="One UUID per action, sent again unchanged when the request is retried: the "
        "first response is returned and nothing is created twice. Optional; kept 24 hours.",
        alias="Idempotency-Key",
    ),
]


def _parse_key(raw: str | None) -> uuid.UUID | None | Response:
    """The key as a UUID, nothing when none was sent, or the `422` for a value that is not one."""
    if raw is None:
        return None
    try:
        parsed = uuid.UUID(raw)
    except ValueError:
        parsed = None
    # Only the canonical written form: no braces, no `urn:`, no missing hyphens.
    if parsed is not None and str(parsed) == raw.lower():
        return parsed
    error = FieldError(
        location=("header", "Idempotency-Key"), code=FIELD_INVALID_FORMAT.code, params={}
    )
    return build_problem_response(
        VALIDATION_FAILED,
        NoParams(),
        errors=(error,),
        request_id=current_request_id.get(),
        headers=NO_STORE,
    )


def _refusal_or_replay(outcome: ClaimOutcome) -> Response | None:
    """The response a claim that did not succeed ends the request with; nothing for a new key."""
    match outcome:
        case Claimed():
            return None
        case Replay():
            stored = outcome.response
            return JSONResponse(stored.body, status_code=stored.status_code, headers=stored.headers)
        case KeyReused():
            return problem(IDEMPOTENCY_KEY_REUSED, headers=NO_STORE)
        case InProgress():
            return problem(IDEMPOTENCY_KEY_IN_PROGRESS, headers=NO_STORE)
        case _:
            assert_never(outcome)


IfMatch = Annotated[
    str | None,
    Header(
        description="The version read with the item, as its `ETag` (a `W/` prefix is accepted); "
        "required.",
        alias="If-Match",
    ),
]


@router.post(
    "/api/orgs/{organization_id}/items",
    operation_id="items_create",
    status_code=201,
    response_model=ItemResponse,
    responses={
        201: {
            "description": "The item, created by the caller.",
            "headers": {
                **_VERSIONED,
                "Location": {
                    "description": "The address of the item.",
                    "schema": {"type": "string"},
                },
            },
        },
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            VALIDATION_FAILED,
            IDEMPOTENCY_KEY_REUSED,
            IDEMPOTENCY_KEY_IN_PROGRESS,
        ),
    },
)
async def items_create(
    body: ItemCreation,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> Response:
    key = _parse_key(idempotency_key)
    if isinstance(key, Response):
        return key
    now = utc_now()
    fingerprint = fingerprint_of(request.method, request.url.path, body.model_dump(mode="json"))
    async with unit_of_work(engine_of(request)) as session:
        # The organization and the membership are locked, so a deletion or a removal cannot slip
        # in between this check and the write (ADR-0054, ADR-0069).
        role = await lock_role_for_write(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.ITEM_CREATE):
            return problem(FORBIDDEN, headers=NO_STORE)
        # After the permission, so a member removed since the first request cannot replay it. The
        # claim waits for a simultaneous request with the same key to commit (ADR-0068).
        if key is not None:
            claimed = _refusal_or_replay(
                await claim(session, context.account_id, key, fingerprint, now)
            )
            if claimed is not None:
                return claimed
        stored = await create_item(
            session,
            NewItem(
                organization_id=context.organization_id,
                created_by=context.account_id,
                title=body.title,
                description=body.description,
                created_at=now,
            ),
        )
        content = _item(stored).model_dump(mode="json")
        headers = {
            "Location": f"/api/orgs/{context.organization_id}/items/{stored.id}",
            "ETag": etag_of(stored.version),
            **NO_STORE,
        }
        # The response is kept in the transaction of the creation: both stand or neither does.
        if key is not None:
            kept = StoredResponse(201, content, headers)
            await store_response(session, context.account_id, key, kept)
    return JSONResponse(content, status_code=201, headers=headers)


@router.get(
    "/api/orgs/{organization_id}/items",
    operation_id=LIST_ENDPOINT,
    response_model=ItemPage,
    responses={
        200: {
            "description": "A page of the organization's items, in the order asked.",
            "headers": _PRIVATE,
        },
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def items_list(
    request: Request,
    response: Response,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    query: Annotated[ItemListQuery, Query()],
) -> ItemPage | Response:
    cursor, sort = query.cursor, query.sort
    # The sort is part of what a cursor is bound to (ADR-0061).
    binding = context_hash(LIST_ENDPOINT, str(context.organization_id), sort.value)
    size = clamp_page_size(query.limit)
    async with unit_of_work(engine_of(request)) as session:
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        if current is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(current.role, Action.ITEM_VIEW):
            return problem(FORBIDDEN, headers=NO_STORE)
        # The cursor is read after the permission: a refused caller learns nothing, not even this.
        after = None if cursor is None else decode_cursor(cursor, binding)
        # An order by title needs the title the page stopped at; a cursor without it is forged.
        if after is not None and sort is ItemSort.TITLE and after.key is None:
            after = None
        if cursor is not None and after is None:
            error = FieldError(location=("query", "cursor"), code=FIELD_INVALID.code, params={})
            return build_problem_response(
                VALIDATION_FAILED,
                NoParams(),
                errors=(error,),
                request_id=current_request_id.get(),
                headers=NO_STORE,
            )
        found = await list_items(session, context.organization_id, sort, after, size + 1)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return ItemPage(
        items=[_item(stored) for stored in found[:size]],
        next_cursor=_next_cursor(found, size, sort, binding),
    )


@router.get(
    "/api/orgs/{organization_id}/items/{item_id}",
    operation_id="items_get",
    response_model=ItemResponse,
    responses={
        200: {"description": "The item.", "headers": _VERSIONED},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def items_get(
    item_id: uuid.UUID,
    request: Request,
    response: Response,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
) -> ItemResponse | Response:
    async with unit_of_work(engine_of(request)) as session:
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        if current is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(current.role, Action.ITEM_VIEW):
            return problem(FORBIDDEN, headers=NO_STORE)
        stored = await read_item(session, context.organization_id, item_id)
    if stored is None:
        return problem(NOT_FOUND, headers=NO_STORE)
    response.headers["ETag"] = etag_of(stored.version)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return _item(stored)


@router.delete(
    "/api/orgs/{organization_id}/items/{item_id}",
    operation_id="items_delete",
    status_code=204,
    responses={
        204: {"description": "The item is deleted.", "headers": _PRIVATE},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            VALIDATION_FAILED,
            PRECONDITION_FAILED,
            PRECONDITION_REQUIRED,
        ),
    },
)
async def items_delete(
    item_id: uuid.UUID,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    if_match: IfMatch = None,
) -> Response:
    tags = parse_if_match(if_match)
    async with unit_of_work(engine_of(request)) as session:
        # The organization and the membership are locked, so a deletion or a removal cannot slip
        # in between this check and the write (ADR-0054, ADR-0069).
        role = await lock_role_for_write(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.ITEM_DELETE):
            return problem(FORBIDDEN, headers=NO_STORE)
        stored = await read_item(session, context.organization_id, item_id)
        # The version is asked only of a caller who may know the item exists.
        if stored is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if isinstance(tags, NoIfMatch):
            return problem(PRECONDITION_REQUIRED, headers=NO_STORE)
        # An early exit: the statement is the guard that decides a race.
        if stored.version not in tags.versions:
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        deleted = await delete_item_with_attachments(
            session, context.organization_id, item_id, stored.version, utc_now()
        )
    if not deleted:
        return problem(PRECONDITION_FAILED, headers=NO_STORE)
    return Response(status_code=204, headers=NO_STORE)


@router.patch(
    "/api/orgs/{organization_id}/items/{item_id}",
    operation_id="items_update",
    response_model=ItemResponse,
    responses={
        200: {"description": "The item after the change.", "headers": _VERSIONED},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            VALIDATION_FAILED,
            PRECONDITION_FAILED,
            PRECONDITION_REQUIRED,
        ),
    },
)
async def items_update(
    item_id: uuid.UUID,
    body: ItemChange,
    request: Request,
    context: Annotated[OrganizationContext, Depends(require_organization_context)],
    if_match: IfMatch = None,
) -> ItemResponse | Response:
    tags = parse_if_match(if_match)
    change = body.named()
    async with unit_of_work(engine_of(request)) as session:
        role = await lock_role_for_write(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.ITEM_UPDATE):
            return problem(FORBIDDEN, headers=NO_STORE)
        stored = await read_item(session, context.organization_id, item_id)
        if stored is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if isinstance(tags, NoIfMatch):
            return problem(PRECONDITION_REQUIRED, headers=NO_STORE)
        # An early exit: the statement of `update_item` is the guard that decides a race.
        if stored.version not in tags.versions:
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        # A change that names nothing is accepted and changes nothing, version included.
        saved = (
            await update_item(
                session,
                context.organization_id,
                item_id,
                ItemEdit(stored.version, change, utc_now()),
            )
            if change
            else stored
        )
    if saved is None:
        return problem(PRECONDITION_FAILED, headers=NO_STORE)
    return JSONResponse(
        _item(saved).model_dump(mode="json"),
        headers={**NO_STORE, "ETag": etag_of(saved.version)},
    )
