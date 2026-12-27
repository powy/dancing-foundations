"""The profile routes: read it, change the display name under optimistic locking (ADR-0072).

`GET /api/account/profile` answers the display name and the version, in the body and in the
`ETag`. `PATCH /api/account/profile` changes the fields it names (ADR-0062) and needs the version
it started from in `If-Match` (ADR-0067): `428` without it, `412` when the profile changed since.
Both need a session, and both answer `401` without one, before the body is validated.
"""

from typing import Annotated, assert_never

from fastapi import Depends, Header, Request, Response
from foundation_auth.reauthentication import CurrentSession
from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.clock import utc_now
from app.core.conditional import NoIfMatch, etag_of, parse_if_match
from app.core.contract_route import api_router
from app.core.current_session import no_session_headers
from app.core.problem_codes import PRECONDITION_FAILED, PRECONDITION_REQUIRED, UNAUTHENTICATED
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.accounts.account_settings import without_defaults
from app.platform.accounts.profiles import (
    ProfileChanged,
    ProfileVersionChanged,
    StoredProfile,
    change_display_name,
    read_profile,
)
from app.platform.accounts.recent_authentication import NO_STORE, require_session

MAX_DISPLAY_NAME_LENGTH = 100

router = api_router()

# What a person typed, without the spaces around it, never empty. PostgreSQL stores no NUL.
DisplayName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_DISPLAY_NAME_LENGTH,
        pattern=r"^[^\x00]*$",
    ),
]


class ProfileChange(BaseModel):
    """A request to change the profile: only the fields it names; `null` clears one (ADR-0062).

    The field is nullable and has no default, so the published schema promises no value for a
    name that is left out: `model_fields_set` tells a name left out from a name cleared.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", json_schema_extra=without_defaults)

    display_name: DisplayName | None = None


class ProfileResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    # The name the members of the account's organizations see, `null` until the person gives one.
    display_name: str | None
    # The version the profile is at, to send back in `If-Match` (also the `ETag`).
    version: int


_VERSION_HEADERS = {
    "ETag": {
        "description": "The version of the profile, a quoted tag; sent back in `If-Match`.",
        "schema": {"type": "string"},
    },
    "Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}},
}


def _answer(response: Response, stored: StoredProfile) -> ProfileResponse:
    response.headers["ETag"] = etag_of(stored.version)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return ProfileResponse(display_name=stored.display_name, version=stored.version)


@router.get(
    "/api/account/profile",
    operation_id="account_profile_get",
    response_model=ProfileResponse,
    responses={
        200: {"description": "The profile and its version.", "headers": _VERSION_HEADERS},
        **problem_responses(UNAUTHENTICATED),
    },
)
async def get_profile(
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> ProfileResponse | Response:
    async with unit_of_work(engine_of(request)) as session:
        stored = await read_profile(session, current.account_id)
    # No profile: the account is being deleted, and its sessions have ended.
    if stored is None:
        return problem(UNAUTHENTICATED, headers=no_session_headers(request.app.state.settings))
    return _answer(response, stored)


@router.patch(
    "/api/account/profile",
    operation_id="account_profile_update",
    response_model=ProfileResponse,
    responses={
        200: {"description": "The profile after the change.", "headers": _VERSION_HEADERS},
        **problem_responses(UNAUTHENTICATED, PRECONDITION_FAILED, PRECONDITION_REQUIRED),
    },
)
async def update_profile(
    body: ProfileChange,
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
    if_match: Annotated[
        str | None,
        Header(
            description="The version read with the profile; required.",
            alias="If-Match",
        ),
    ] = None,
) -> ProfileResponse | Response:
    tags = parse_if_match(if_match)
    if isinstance(tags, NoIfMatch):
        return problem(PRECONDITION_REQUIRED, headers=NO_STORE)
    async with unit_of_work(engine_of(request)) as session:
        stored = await read_profile(session, current.account_id)
        if stored is None:
            return problem(UNAUTHENTICATED, headers=no_session_headers(request.app.state.settings))
        # An early exit: the statement of `change_display_name` is the guard that decides a race.
        if stored.version not in tags.versions:
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        if "display_name" not in body.model_fields_set:
            # Nothing is named, so nothing changes: no write, no new version.
            return _answer(response, stored)
        changed = await change_display_name(
            session, current.account_id, body.display_name, stored.version, utc_now()
        )
    match changed:
        case ProfileChanged(profile=profile):
            return _answer(response, profile)
        case ProfileVersionChanged():
            return problem(PRECONDITION_FAILED, headers=NO_STORE)
        case _:
            assert_never(changed)
