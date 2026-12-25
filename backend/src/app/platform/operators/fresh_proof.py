"""A signed-in operator proves the second factor again (ADR-0116, rule 11; BKO-D47).

A sensitive request needs a proof less than five minutes old. The sign-in is the first one; this one
moves the instant of the session it is given in, and of no other.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, replace
from typing import Final

from foundation_auth.second_factor import TotpEncryptionKey
from foundation_auth.sessions import SessionLifetimes, is_recent
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.operators.factors import SecondFactorProof, use_second_factor
from app.platform.operators.models import Operator, OperatorSession
from app.platform.operators.sessions import SignedInOperator, find_session

FRESH_PROOF_LIFETIME: Final = dt.timedelta(minutes=5)


@dataclass(frozen=True)
class SessionEnded:
    """The session ended, or its operator was suspended, since the request began."""


@dataclass(frozen=True)
class FreshProofRefused:
    """The code is wrong or already used; the session stays as it was."""


def proof_is_fresh(proved_at: dt.datetime, now: dt.datetime) -> bool:
    return is_recent(now, proved_at, FRESH_PROOF_LIFETIME)


async def prove_again(  # noqa: PLR0913 - what the proof needs, each on its own
    session: AsyncSession,
    operator_id: uuid.UUID,
    session_token: str | None,
    proof: SecondFactorProof,
    key: TotpEncryptionKey,
    lifetimes: SessionLifetimes,
    now: dt.datetime,
) -> SignedInOperator | SessionEnded | FreshProofRefused:
    """Use the code up and write the instant of the proof on the session, on the caller's
    transaction."""
    await session.execute(select(Operator.id).where(Operator.id == operator_id).with_for_update())
    # Read again once the lock is held: the attempt was counted since the session was found.
    current = await find_session(session, session_token, lifetimes, now)
    if current is None:
        return SessionEnded()
    # A sign-out takes no lock on the operator: this one makes it wait, or finds its work done.
    held = await session.scalar(
        select(OperatorSession.id).where(OperatorSession.id == current.session_id).with_for_update()
    )
    if held is None:
        return SessionEnded()
    if not await use_second_factor(session, current.operator_id, proof, key, now):
        return FreshProofRefused()
    await session.execute(
        update(OperatorSession)
        .where(OperatorSession.id == current.session_id)
        .values(second_factor_proved_at=now)
    )
    return replace(current, second_factor_proved_at=now)
