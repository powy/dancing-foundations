"""The routes of an item's attachments, under `/api/orgs/{organization_id}/items/{item_id}/attachments`.

The example every feature with files copies (ADR-0055). The bytes travel through the files
module's two-step upload, with the policy `item_attachment`; attaching then links the `ready`
file to the item. Reading needs `item.view`, attaching and detaching `item.update`, both asked
again in the route's own unit of work (ADR-0045). An item, an attachment or a file of another
organization is a `404` or a refused field, never a `403` (ADR-0054). A download is always an
attachment, read after the transaction is closed (ADR-0009, ADR-0058).
"""

import uuid
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import format_instant, utc_now
from app.core.contract_route import api_router
from app.core.current_session import NO_STORE
from app.core.problem_codes import (
    CONFLICT,
    FIELD_INVALID,
    FORBIDDEN,
    NOT_FOUND,
    SERVICE_UNAVAILABLE,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, build_problem_response, problem
from app.core.request_id import current_request_id
from app.core.storage import FileStorage
from app.core.unit_of_work import engine_of, unit_of_work
from app.features.items import attachments
from app.features.items.attachments import StoredAttachment
from app.platform.files.api import (
    Download,
    DownloadForbidden,
    DownloadNotFound,
    content_disposition,
    open_download,
    storage_of,
)
from app.platform.organizations.api import (
    Action,
    OrganizationContext,
    can,
    find_organization_context,
    lock_role_for_write,
    require_organization_context,
)

router = api_router()

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
Context = Annotated[OrganizationContext, Depends(require_organization_context)]
Storage = Annotated[FileStorage, Depends(storage_of)]
_PRIVATE = {"Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}}}
_BASE = "/api/orgs/{organization_id}/items/{item_id}/attachments"


class AttachmentRequest(BaseModel):
    """What attaching gives: the file the upload made `ready`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file_id: Annotated[uuid.UUID, Field(description="The `ready` file to attach to the item.")]


class AttachmentResponse(BaseModel):
    """An attachment: its own identifier, and what its file says of itself."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    file_id: uuid.UUID
    name: str
    size_bytes: int
    type: str
    created_at: Instant


class AttachmentList(BaseModel):
    """The attachments of an item, oldest first."""

    model_config = ConfigDict(frozen=True)

    attachments: list[AttachmentResponse]


def _attachment(stored: StoredAttachment) -> AttachmentResponse:
    return AttachmentResponse(
        id=stored.id,
        file_id=stored.file_id,
        name=stored.name,
        size_bytes=stored.size_bytes,
        type=stored.type,
        created_at=format_instant(stored.created_at),
    )


def _invalid_file() -> Response:
    error = FieldError(location=("body", "file_id"), code=FIELD_INVALID.code, params={})
    return build_problem_response(
        VALIDATION_FAILED,
        NoParams(),
        errors=(error,),
        request_id=current_request_id.get(),
        headers=NO_STORE,
    )


@router.get(
    _BASE,
    operation_id="items_list_attachments",
    response_model=AttachmentList,
    responses={
        200: {"description": "The item's attachments.", "headers": _PRIVATE},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def items_list_attachments(
    item_id: uuid.UUID, request: Request, response: Response, context: Context
) -> AttachmentList | Response:
    async with unit_of_work(engine_of(request)) as session:
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        if current is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(current.role, Action.ITEM_VIEW):
            return problem(FORBIDDEN, headers=NO_STORE)
        found = await attachments.list_attachments(session, context.organization_id, item_id)
    if isinstance(found, attachments.ItemNotFound):
        return problem(NOT_FOUND, headers=NO_STORE)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return AttachmentList(attachments=[_attachment(stored) for stored in found])


@router.post(
    _BASE,
    operation_id="items_attach_file",
    status_code=201,
    response_model=AttachmentResponse,
    responses={
        201: {"description": "The file is attached.", "headers": _PRIVATE},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED, CONFLICT),
    },
)
async def items_attach_file(
    item_id: uuid.UUID,
    body: AttachmentRequest,
    request: Request,
    response: Response,
    context: Context,
) -> AttachmentResponse | Response:
    async with unit_of_work(engine_of(request)) as session:
        role = await lock_role_for_write(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.ITEM_UPDATE):
            return problem(FORBIDDEN, headers=NO_STORE)
        outcome = await attachments.attach(
            session,
            organization_id=context.organization_id,
            item_id=item_id,
            file_id=body.file_id,
            account_id=context.account_id,
            now=utc_now(),
        )
    match outcome:
        case attachments.ItemNotFound():
            return problem(NOT_FOUND, headers=NO_STORE)
        case attachments.FileNotAttachable():
            return _invalid_file()
        case attachments.AlreadyAttached():
            return problem(CONFLICT, headers=NO_STORE)
        case StoredAttachment():
            response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
            response.headers["Location"] = (
                f"/api/orgs/{context.organization_id}/items/{item_id}/attachments/{outcome.id}"
            )
            return _attachment(outcome)


@router.get(
    _BASE + "/{attachment_id}/content",
    operation_id="items_download_attachment",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The file's bytes, always as an attachment.",
            "headers": _PRIVATE,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        **problem_responses(
            UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED, SERVICE_UNAVAILABLE
        ),
    },
)
async def items_download_attachment(
    item_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    context: Context,
    storage: Storage,
) -> Response:
    async with unit_of_work(engine_of(request)) as session:
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        if current is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(current.role, Action.ITEM_VIEW):
            return problem(FORBIDDEN, headers=NO_STORE)
        file_id = await attachments.file_of_attachment(
            session, context.organization_id, item_id, attachment_id
        )
    if file_id is None:
        return problem(NOT_FOUND, headers=NO_STORE)
    outcome = await open_download(engine_of(request), storage, context, file_id)
    match outcome:
        case DownloadNotFound():
            return problem(NOT_FOUND, headers=NO_STORE)
        case DownloadForbidden():
            return problem(FORBIDDEN, headers=NO_STORE)
        case Download():
            return StreamingResponse(
                outcome.chunks,
                media_type=outcome.file.type,
                headers={
                    "Content-Length": str(outcome.file.size_bytes),
                    "Content-Disposition": content_disposition(outcome.file.name),
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": NO_STORE["Cache-Control"],
                },
            )


@router.delete(
    _BASE + "/{attachment_id}",
    operation_id="items_delete_attachment",
    status_code=204,
    responses={
        204: {"description": "The attachment is deleted.", "headers": _PRIVATE},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def items_delete_attachment(
    item_id: uuid.UUID, attachment_id: uuid.UUID, request: Request, context: Context
) -> Response:
    async with unit_of_work(engine_of(request)) as session:
        role = await lock_role_for_write(session, context)
        if role is None:
            return problem(NOT_FOUND, headers=NO_STORE)
        if not can(role, Action.ITEM_UPDATE):
            return problem(FORBIDDEN, headers=NO_STORE)
        removed = await attachments.detach(
            session, context.organization_id, item_id, attachment_id, utc_now()
        )
    if not removed:
        return problem(NOT_FOUND, headers=NO_STORE)
    return Response(status_code=204, headers=NO_STORE)
