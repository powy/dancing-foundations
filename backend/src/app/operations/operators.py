"""The operator commands: invite an operator, reset their access; the code of the fixed test secret
(ADR-0116, BKO-R4, BKO-R7)."""

import datetime as dt
import uuid
from typing import Final, assert_never

from foundation_auth.second_factor import current_totp_code
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.operator import OperatorContext, mask_email
from app.operations.result import DONE_EXIT_CODE, CommandResult, instant_text, refused
from app.operations.transaction import run_operation
from app.platform.operators.api import (
    InvalidAddress,
    InvalidDisplayName,
    NewOperator,
    OperatorAccessReset,
    OperatorAlreadyExists,
    OperatorInvitationEmailContext,
    OperatorInvited,
    OperatorIsSuspended,
    OperatorNotFound,
    OperatorRole,
    StartedInvitation,
    find_operator_id,
    invite_operator,
    new_operator,
    operator_address,
    reset_operator_access,
)

NO_SUCH_OPERATOR: Final = "no operator has this address"
NO_BACKOFFICE_URL: Final = "APP_BACKOFFICE_URL is not set: the link of the invitation needs it"


async def create(  # noqa: PLR0913 - the command's own inputs
    engine: AsyncEngine,
    settings: Settings,
    context: OperatorContext,
    *,
    address: str,
    display_name: str,
    role: OperatorRole,
    language: str | None,
    dry_run: bool,
) -> CommandResult:
    """Write an invited operator, queue the email with the link and show the enrollment code once."""
    email_context = _invitation_email_context(settings)
    if email_context is None:
        return refused(NO_BACKOFFICE_URL)
    chosen_language = language or settings.enabled_locales[0]
    if chosen_language not in settings.enabled_locales:
        return refused("the language is not one the application offers")
    checked = new_operator(address, display_name, role, chosen_language)
    match checked:
        case InvalidAddress():
            return refused("no email can be sent to this address")
        case InvalidDisplayName():
            return refused(
                "the name is 1 to 100 characters, with no line break or other control character"
            )
        case NewOperator() as operator:
            now = utc_now()
            outcome = await run_operation(
                engine,
                lambda session: invite_operator(session, operator, context, email_context, now),
                dry_run=dry_run,
            )
            return _describe_creation(outcome, operator, dry_run=dry_run)
        case unreachable:
            assert_never(unreachable)


async def reset(
    engine: AsyncEngine,
    settings: Settings,
    context: OperatorContext,
    *,
    address: str,
    dry_run: bool,
) -> CommandResult:
    """End everything an operator signs in with, and invite them again: the link by email, the code
    in the answer."""
    email_context = _invitation_email_context(settings)
    if email_context is None:
        return refused(NO_BACKOFFICE_URL)
    email = operator_address(address)
    if email is None:
        return refused(NO_SUCH_OPERATOR)
    now = utc_now()

    async def find_and_reset(session: AsyncSession) -> CommandResult:
        operator_id = await find_operator_id(session, email)
        if operator_id is None:
            return refused(NO_SUCH_OPERATOR)
        outcome = await reset_operator_access(session, operator_id, context, email_context, now)
        return _describe_reset(outcome, operator_id, mask_email(email), dry_run=dry_run)

    return await run_operation(engine, find_and_reset, dry_run=dry_run)


def totp_code(settings: Settings, now: dt.datetime) -> CommandResult:
    """The current code of the fixed authenticator secret, which production never has (ADR-0116)."""
    secret = settings.operator_fixed_totp_secret_bytes()
    if secret is None:
        return refused(
            "APP_OPERATOR_FIXED_TOTP_SECRET is not set: only development and tests have it"
        )
    code = current_totp_code(secret, now)
    return CommandResult(DONE_EXIT_CODE, {"ok": True, "code": code}, (code,))


def _invitation_email_context(settings: Settings) -> OperatorInvitationEmailContext | None:
    if settings.backoffice_url is None:
        return None
    return OperatorInvitationEmailContext(settings.backoffice_url, settings.application_name)


def _describe_creation(
    outcome: OperatorInvited | OperatorAlreadyExists, operator: NewOperator, *, dry_run: bool
) -> CommandResult:
    who = f"{mask_email(operator.email)} as {operator.role.value}"
    match outcome:
        case OperatorAlreadyExists():
            return refused("an operator already has this address")
        case OperatorInvited() if dry_run:
            # The secrets of a preview were rolled back with it: showing them would mislead.
            return CommandResult(
                DONE_EXIT_CODE,
                {"ok": True, "dry_run": True, "role": operator.role.value},
                (f"would invite {who}",),
            )
        case OperatorInvited(invitation=invitation):
            return CommandResult(
                DONE_EXIT_CODE,
                {
                    "ok": True,
                    "dry_run": False,
                    "operator_id": outcome.operator_id,
                    "operation_id": outcome.operation_id,
                    "role": operator.role.value,
                    "expires_at": invitation.expires_at,
                    "enrollment_code": invitation.enrollment_code,
                },
                (f"invited {who}: operator {outcome.operator_id}", *_invitation_lines(invitation)),
            )
        case unreachable:
            assert_never(unreachable)


def _describe_reset(
    outcome: OperatorAccessReset | OperatorNotFound | OperatorIsSuspended,
    operator_id: uuid.UUID,
    who: str,
    *,
    dry_run: bool,
) -> CommandResult:
    match outcome:
        case OperatorNotFound():
            return refused(NO_SUCH_OPERATOR)
        case OperatorIsSuspended():
            return refused("the operator is suspended: a reset would let them back in")
        case OperatorAccessReset() if dry_run:
            return CommandResult(
                DONE_EXIT_CODE,
                {"ok": True, "dry_run": True, "operator_id": operator_id},
                (f"would reset the access of {who}: operator {operator_id}",),
            )
        case OperatorAccessReset(operation_id=operation_id, invitation=invitation):
            return CommandResult(
                DONE_EXIT_CODE,
                {
                    "ok": True,
                    "dry_run": False,
                    "operator_id": operator_id,
                    "operation_id": operation_id,
                    "expires_at": invitation.expires_at,
                    "enrollment_code": invitation.enrollment_code,
                },
                (
                    f"reset the access of {who}: operator {operator_id}",
                    *_invitation_lines(invitation),
                ),
            )
        case unreachable:
            assert_never(unreachable)


def _invitation_lines(invitation: StartedInvitation) -> tuple[str, ...]:
    return (
        f"enrollment code: {invitation.enrollment_code}",
        "it is shown only now: give it to the person yourself, never by email",
        f"the invitation expires at {instant_text(invitation.expires_at)}",
    )
