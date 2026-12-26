"""Invite an operator: the one way an operator comes to exist (ADR-0116, BKO-R4, BKO-R7).

The command line calls it for the first operator. The invitation needs two secrets to be accepted:
the token of the emailed link and the enrollment code, which the caller shows once. Only their
hashes are stored, so neither can be shown again.
"""

import datetime as dt
import unicodedata
import uuid
from dataclasses import dataclass, field

from foundation_auth.emails import normalize_email
from foundation_auth.second_factor import issue_enrollment_code
from foundation_auth.tokens import issue_token
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.core.operator import OperatorContext
from app.platform.audit.api import (
    OPS_OPERATOR_INVITED,
    Target,
    operator_actor,
    operator_role_details,
    record_event,
)
from app.platform.email.api import is_sendable_address, queue_email
from app.platform.operators.invitation_emails import (
    OperatorInvitationEmail,
    OperatorInvitationEmailContext,
    render_operator_invitation,
)
from app.platform.operators.models import (
    Operator,
    OperatorInvitation,
    OperatorRole,
    OperatorStatus,
)

OPERATOR_INVITATION_LIFETIME = dt.timedelta(hours=24)
MAX_DISPLAY_NAME_LENGTH = 100
# Control characters, line and paragraph separators, and what no text encoding can store.
REFUSED_NAME_CATEGORIES = frozenset({"Cc", "Zl", "Zp", "Cs"})


@dataclass(frozen=True)
class NewOperator:
    """An operator to invite, checked: a normalized address the outbox accepts, a trimmed name."""

    email: str
    display_name: str
    role: OperatorRole
    language: str


@dataclass(frozen=True)
class InvalidAddress:
    """No email can be sent to the address given."""


@dataclass(frozen=True)
class InvalidDisplayName:
    """The name is empty, too long, or holds a line break or another control character."""


@dataclass(frozen=True)
class StartedInvitation:
    """An open invitation, its email queued; `enrollment_code` is shown once and never stored."""

    expires_at: dt.datetime
    enrollment_code: str = field(repr=False)


@dataclass(frozen=True)
class OperatorInvited:
    """The operator exists and is invited."""

    operator_id: uuid.UUID
    operation_id: uuid.UUID
    invitation: StartedInvitation


@dataclass(frozen=True)
class OperatorAlreadyExists:
    """An operator has this address, whatever their status: nothing was written."""


def operator_address(submitted: str) -> str | None:
    """The stored form of an operator's address, or `None` when no email can be sent to it."""
    email = normalize_email(submitted)
    return email if email is not None and is_sendable_address(email) else None


def new_operator(
    address: str, display_name: str, role: OperatorRole, language: str
) -> NewOperator | InvalidAddress | InvalidDisplayName:
    """Check what a person typed and put it in its stored form."""
    email = operator_address(address)
    if email is None:
        return InvalidAddress()
    name = display_name.strip()
    if not 1 <= len(name) <= MAX_DISPLAY_NAME_LENGTH or any(
        unicodedata.category(character) in REFUSED_NAME_CATEGORIES for character in name
    ):
        return InvalidDisplayName()
    return NewOperator(email, name, role, language)


async def invite_operator(
    session: AsyncSession,
    operator: NewOperator,
    context: OperatorContext,
    email_context: OperatorInvitationEmailContext,
    now: dt.datetime,
) -> OperatorInvited | OperatorAlreadyExists:
    """Write the invited operator, the invitation, its email and its audit event; never commits.

    The unique address decides between two calls at once: the second writes nothing (ADR-0069).
    """
    operator_id = await session.scalar(
        insert(Operator)
        .values(
            id=new_identifier(),
            email=operator.email,
            display_name=operator.display_name,
            role=operator.role,
            status=OperatorStatus.INVITED,
            language=operator.language,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[Operator.email])
        .returning(Operator.id)
    )
    if operator_id is None:
        return OperatorAlreadyExists()
    invitation = await start_invitation(
        session, operator_id, operator.email, operator.language, email_context, now
    )
    operation_id = new_identifier()
    await record_event(
        session,
        OPS_OPERATOR_INVITED,
        operator_actor(),
        None,
        Target("operator", operator_id),
        operator_role_details(context, operator.role.value),
        now,
        operation_id,
    )
    return OperatorInvited(operator_id, operation_id, invitation)


async def start_invitation(  # noqa: PLR0913 - what the invitation and its email need
    session: AsyncSession,
    operator_id: uuid.UUID,
    address: str,
    language: str,
    email_context: OperatorInvitationEmailContext,
    now: dt.datetime,
) -> StartedInvitation:
    """Write an invitation for an operator who has none open, and queue the email of its link."""
    token, code = issue_token(), issue_enrollment_code()
    expires_at = now + OPERATOR_INVITATION_LIFETIME
    session.add(
        OperatorInvitation(
            id=new_identifier(),
            operator_id=operator_id,
            token_hash=token.token_hash,
            enrollment_code_hash=code.code_hash,
            created_at=now,
            expires_at=expires_at,
        )
    )
    email = OperatorInvitationEmail(address, language, token.value, OPERATOR_INVITATION_LIFETIME)
    await queue_email(session, render_operator_invitation(email, email_context))
    return StartedInvitation(expires_at, code.value)
