"""The account deletion route: ask for it, with a recent proof of identity (C08, ADR-0070, ADR-0072).

`POST /api/account/delete` blocks the account first and answers `202`: in one transaction the
account becomes `being_deleted` (its sessions are deleted, sign-in is refused), the request is
written to the audit log and the task that completes the deletion is queued. The cleanup of the
organizations, the files and the data, and the anonymization, are that task's (`app.workflows`).
A person who is the only owner of an organization that has other members is refused with `409`
before anything is written: another member must be made owner first (C11).

The route needs a recent proof of identity, and answers `403` `reauthentication_required` without
one. The session's cookie is cleared in the answer: the session no longer exists.
"""

import logging
from typing import Annotated

from fastapi import Depends, Request, Response
from foundation_auth.account_deletion import (
    AccountBlocked,
    AccountNotActive,
    block_account_for_deletion,
)
from foundation_auth.reauthentication import CurrentSession
from foundation_auth.sessions import clear_cookie_header
from foundation_auth.sign_in import Occasion
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.identifiers import new_identifier
from app.core.problem_codes import (
    CONFLICT,
    FIELD_INVALID_CHOICE,
    REAUTHENTICATION_REQUIRED,
    SERVICE_UNAVAILABLE,
    UNAUTHENTICATED,
    VALIDATION_FAILED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.request_id import current_request_id
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.accounts.deletion import DELETE_ACCOUNT, DeleteAccountArguments
from app.platform.accounts.recent_authentication import NO_STORE, require_recent_authentication
from app.platform.accounts.routes import LANGUAGE_FORMAT, invalid_field, refuse_fields
from app.platform.audit.api import (
    ACCOUNT_DELETION_REQUESTED,
    NoDetails,
    Target,
    account_actor,
    record_event,
)
from app.platform.organizations.api import (
    organizations_left_without_owner,
    revoke_invitations_sent_by,
)
from app.platform.tasks.api import enqueue

logger = logging.getLogger(__name__)

# No release flag, like sign-in: deleting needs a session, and only sign-up (behind `sign_up`)
# makes an account.
router = api_router()


class AccountDeletionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # The language of the confirmation email, one the application offers; the first by default.
    language: Annotated[str | None, Field(pattern=LANGUAGE_FORMAT, max_length=35)] = None


@router.post(
    "/api/account/delete",
    operation_id="account_delete",
    status_code=202,
    response_class=Response,
    # 403: the session's last proof of identity is too old. 409: the person is the only owner of
    # an organization that has other members.
    responses={
        202: {"description": "The account is blocked and its deletion is under way."},
        **problem_responses(
            UNAUTHENTICATED,
            REAUTHENTICATION_REQUIRED,
            CONFLICT,
            VALIDATION_FAILED,
            SERVICE_UNAVAILABLE,
        ),
    },
)
async def account_delete(
    body: AccountDeletionRequest,
    request: Request,
    current: Annotated[CurrentSession, Depends(require_recent_authentication)],
) -> Response:
    """Block the account and queue its deletion; refuse while it is the last owner of a team."""
    settings: Settings = request.app.state.settings
    if settings.public_url is None:
        # The confirmation email needs it: refuse before the account is blocked, not after.
        logger.error("an account deletion needs APP_PUBLIC_URL to make its confirmation email")
        return problem(SERVICE_UNAVAILABLE)
    language = body.language or settings.enabled_locales[0]
    if language not in settings.enabled_locales:
        return refuse_fields(invalid_field("language", FIELD_INVALID_CHOICE.code))
    now = utc_now()
    operation_id = new_identifier()
    refused: Response | None = None
    async with unit_of_work(engine_of(request)) as session:
        # The organizations are locked and counted first: a decision is taken before any write.
        if await organizations_left_without_owner(session, current.account_id):
            refused = problem(CONFLICT, headers=NO_STORE)
            raise RollBack
        blocked = await block_account_for_deletion(
            session, current.account_id, Occasion(now, current_request_id.get())
        )
        if isinstance(blocked, AccountNotActive):
            # Another request blocked it first: this session was already gone.
            refused = problem(UNAUTHENTICATED, headers=NO_STORE)
            raise RollBack
        assert isinstance(blocked, AccountBlocked)  # noqa: S101 - narrows the union for mypy
        # An invitation is valid only while its sender may invite: none is accepted from now on.
        await revoke_invitations_sent_by(session, current.account_id, now)
        await record_event(
            session,
            ACCOUNT_DELETION_REQUESTED,
            account_actor(current.account_id),
            None,
            Target("account", current.account_id),
            NoDetails(),
            now,
            operation_id,
        )
        await enqueue(
            session,
            DELETE_ACCOUNT,
            DeleteAccountArguments(
                account_id=current.account_id, operation_id=operation_id, language=language
            ),
            lock=str(current.account_id),
        )
    if refused is not None:
        return refused
    return Response(
        status_code=202,
        headers={"Set-Cookie": clear_cookie_header(settings.session_cookie()), **NO_STORE},
    )
