"""Invite an operator: the one way an operator comes to exist (ADR-0116, BKO-R4, BKO-R7).

The command line calls it for the first operator. The invitation needs two secrets to be accepted:
the token of the emailed link and the enrollment code, which the caller shows once. Only their
hashes are stored, so neither can be shown again.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.operator import OperatorContext
from app.platform.operators.invitation_emails import OperatorInvitationEmailContext
from app.platform.operators.models import OperatorRole

OPERATOR_INVITATION_LIFETIME = dt.timedelta(hours=24)
MAX_DISPLAY_NAME_LENGTH = 100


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
class OperatorInvited:
    """The operator exists and is invited; `enrollment_code` is shown once and never stored."""

    operator_id: uuid.UUID
    operation_id: uuid.UUID
    expires_at: dt.datetime
    enrollment_code: str = field(repr=False)


@dataclass(frozen=True)
class OperatorAlreadyExists:
    """An operator has this address, whatever their status: nothing was written."""


def new_operator(
    address: str, display_name: str, role: OperatorRole, language: str
) -> NewOperator | InvalidAddress | InvalidDisplayName:
    """Check what a person typed and put it in its stored form."""
    raise NotImplementedError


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
    raise NotImplementedError
