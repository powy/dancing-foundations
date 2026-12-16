"""The account settings routes: read them, change them under optimistic locking (C04, ADR-0016).

`GET /api/account/settings` answers the settings and their version, in the body and in the
`ETag`. `PATCH /api/account/settings` merges the settings it names into the stored ones (ADR-0062)
and needs the version it started from in `If-Match` (ADR-0067): `428` without it, `412` when the
settings changed since, so two changes made from the same version never overwrite each other.
Both need a session, and both answer `401` without one, before any body is read.

Each route reads, decides, then writes inside one unit of work (rule 4); the refusals are returned.
"""

from typing import Annotated, assert_never

from fastapi import Depends, Header, Request, Response
from foundation_auth.reauthentication import CurrentSession
from pydantic import BaseModel, ConfigDict

from app.core.clock import utc_now
from app.core.conditional import NoIfMatch, etag_of, parse_if_match
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.problem_codes import (
    FIELD_INVALID_CHOICE,
    PRECONDITION_FAILED,
    PRECONDITION_REQUIRED,
    UNAUTHENTICATED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.account_settings import (
    AccountSettings,
    AccountSettingsChange,
    SettingsSaved,
    SettingsVersionChanged,
    Theme,
    merge_document,
    read_settings,
    save_settings,
)
from app.platform.accounts.recent_authentication import NO_STORE, require_session
from app.platform.accounts.routes import invalid_field, refuse_fields

# No release flag, like sign-in: settings need a session, and only sign-up (behind `sign_up`)
# makes an account.
router = api_router()


class AccountSettingsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    theme: Theme
    language: str | None
    time_zone: str | None
    product_emails: bool
    # The version the settings are at, to send back in `If-Match` (also the `ETag`).
    version: int


_VERSION_HEADERS = {
    "ETag": {
        "description": "The version of the settings, a quoted tag; sent back in `If-Match`.",
        "schema": {"type": "string"},
    },
    "Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}},
}


def _answer(
    response: Response, document: dict[str, object], version: int
) -> AccountSettingsResponse:
    """The settings as the client sees them: the declared settings, with the defaults filled in."""
    settings = AccountSettings.model_validate(document)
    response.headers["ETag"] = etag_of(version)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return AccountSettingsResponse(
        theme=settings.theme,
        language=settings.language,
        time_zone=settings.time_zone,
        product_emails=settings.product_emails,
        version=version,
    )


@router.get(
    "/api/account/settings",
    operation_id="account_settings_get",
    responses={
        200: {"description": "The settings and their version.", "headers": _VERSION_HEADERS},
        **problem_responses(UNAUTHENTICATED),
    },
)
async def get_settings(
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> AccountSettingsResponse:
    async with unit_of_work(engine_of(request)) as session:
        stored = await read_settings(session, current.account_id)
    return _answer(response, stored.document, stored.version)


@router.patch(
    "/api/account/settings",
    operation_id="account_settings_update",
    response_model=AccountSettingsResponse,
    responses={
        200: {"description": "The settings after the change.", "headers": _VERSION_HEADERS},
        **problem_responses(UNAUTHENTICATED, PRECONDITION_FAILED, PRECONDITION_REQUIRED),
    },
)
async def update_settings(
    body: AccountSettingsChange,
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
    if_match: Annotated[
        str | None,
        Header(
            description="The version read with the settings; required.",
            alias="If-Match",
        ),
    ] = None,
) -> AccountSettingsResponse | Response:
    tags = parse_if_match(if_match)
    if isinstance(tags, NoIfMatch):
        return problem(PRECONDITION_REQUIRED, headers=NO_STORE)
    change = body.named()
    settings: Settings = request.app.state.settings
    language = change.get("language")
    if language is not None and language not in settings.enabled_locales:
        return refuse_fields(invalid_field("language", FIELD_INVALID_CHOICE.code))
    async with unit_of_work(engine_of(request)) as session:
        stored = await read_settings(session, current.account_id)
        # An early exit: the statement of `save_settings` is the guard that decides a race.
        if stored.version not in tags.versions:
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        merged = merge_document(stored.document, change)
        AccountSettings.model_validate(merged)  # the whole document must stay valid
        saved = await save_settings(session, current.account_id, stored.version, merged, utc_now())
    match saved:
        case SettingsSaved(version=version, document=document):
            return _answer(response, document, version)
        case SettingsVersionChanged():
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        case _:
            assert_never(saved)
