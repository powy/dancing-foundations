"""Reset an operator's access: nothing they signed in with works any more, and a new invitation
starts (ADR-0116, rule 9; BKO-R7, BKO-D50).

An operator who lost their password or their authenticators has no other way back: neither is ever
reset by email. The functions work on the caller's session and never commit.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.operator import OperatorContext
from app.platform.operators.invitation_emails import OperatorInvitationEmailContext
from app.platform.operators.invitations import StartedInvitation


@dataclass(frozen=True)
class OperatorAccessReset:
    """The operator is invited again; nothing from before opens anything."""

    operation_id: uuid.UUID
    invitation: StartedInvitation


@dataclass(frozen=True)
class OperatorNotFound:
    """No operator has this identifier: nothing was written."""


@dataclass(frozen=True)
class OperatorIsSuspended:
    """A reset would give a suspended operator a way back in: nothing was written."""


async def find_operator_id(session: AsyncSession, address: str) -> uuid.UUID | None:
    """The operator with this normalized address."""
    raise NotImplementedError


async def reset_operator_access(
    session: AsyncSession,
    operator_id: uuid.UUID,
    context: OperatorContext,
    email_context: OperatorInvitationEmailContext,
    now: dt.datetime,
) -> OperatorAccessReset | OperatorNotFound | OperatorIsSuspended:
    """End every way in the operator has and start a new invitation, in the caller's transaction."""
    raise NotImplementedError
