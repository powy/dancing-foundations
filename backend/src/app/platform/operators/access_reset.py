"""Reset an operator's access: nothing they signed in with works any more, and a new invitation
starts (ADR-0116, rule 9; BKO-R7, BKO-D50).

An operator who lost their password or their authenticators has no other way back: neither is ever
reset by email. The functions work on the caller's session and never commit.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.core.operator import OperatorContext
from app.platform.audit.api import (
    OPS_OPERATOR_ACCESS_RESET,
    Target,
    operation_details,
    operator_actor,
    record_event,
)
from app.platform.operators.invitation_emails import OperatorInvitationEmailContext
from app.platform.operators.invitations import StartedInvitation, start_invitation
from app.platform.operators.models import (
    Operator,
    OperatorCredential,
    OperatorFactor,
    OperatorInvitation,
    OperatorPendingSignIn,
    OperatorSession,
    OperatorStatus,
)

# Everything that signs in or enrolls. The invitations first: an acceptance under way holds its own
# and has yet to write the password, which the statements after this one then find.
WAYS_IN: Final = (
    OperatorInvitation,
    OperatorCredential,
    OperatorFactor,
    OperatorPendingSignIn,
    OperatorSession,
)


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
    operator_id: uuid.UUID | None = await session.scalar(
        select(Operator.id).where(Operator.email == address)
    )
    return operator_id


async def reset_operator_access(
    session: AsyncSession,
    operator_id: uuid.UUID,
    context: OperatorContext,
    email_context: OperatorInvitationEmailContext,
    now: dt.datetime,
) -> OperatorAccessReset | OperatorNotFound | OperatorIsSuspended:
    """End every way in the operator has and start a new invitation, in the caller's transaction."""
    # `key_share` lets an acceptance under way write the password, which refers to this row: a full
    # lock would wait for its invitation while it waits for this one (BKO-D50).
    operator = await session.scalar(
        select(Operator).where(Operator.id == operator_id).with_for_update(key_share=True)
    )
    if operator is None:
        return OperatorNotFound()
    if operator.status == OperatorStatus.SUSPENDED:
        return OperatorIsSuspended()
    for table in WAYS_IN:
        await session.execute(delete(table).where(table.operator_id == operator_id))
    await session.execute(
        update(Operator)
        .where(Operator.id == operator_id)
        .values(status=OperatorStatus.INVITED, version=Operator.version + 1, updated_at=now)
    )
    invitation = await start_invitation(
        session, operator_id, operator.email, operator.language, email_context, now
    )
    operation_id = new_identifier()
    await record_event(
        session,
        OPS_OPERATOR_ACCESS_RESET,
        operator_actor(),
        None,
        Target("operator", operator_id),
        operation_details(context),
        now,
        operation_id,
    )
    return OperatorAccessReset(operation_id, invitation)
