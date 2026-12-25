"""A signed-in operator proves the second factor again (ADR-0116, rule 11; BKO-D47).

A sensitive request needs a proof less than five minutes old. The sign-in is the first one; this one
moves the instant of the session it is given in, and of no other, and gives it a new token: one
copied before does not become freshly proved (BKO-D48).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field, replace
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
class SessionInUse:
    """The session a request came with: whose it is, its token, and how long it lives."""

    operator_id: uuid.UUID
    token: str | None = field(repr=False)
    lifetimes: SessionLifetimes


@dataclass(frozen=True)
class SessionEnded:
    """The session ended, or its operator was suspended, since the request began."""


@dataclass(frozen=True)
class FreshProofRefused:
    """The code is wrong or already used; the session stays as it was."""


def proof_is_fresh(proved_at: dt.datetime, now: dt.datetime) -> bool:
    return is_recent(now, proved_at, FRESH_PROOF_LIFETIME)


async def hold_session(
    session: AsyncSession, in_use: SessionInUse, now: dt.datetime
) -> SignedInOperator | SessionEnded:
    """The session read again, its operator's row and its own locked until the transaction ends."""
    await session.execute(
        select(Operator.id).where(Operator.id == in_use.operator_id).with_for_update()
    )
    # Once the lock is held: the session was found in a transaction that is over.
    current = await find_session(session, in_use.token, in_use.lifetimes, now)
    if current is None:
        return SessionEnded()
    # A sign-out takes no lock on the operator: this one makes it wait, or finds its work done.
    held = await session.scalar(
        select(OperatorSession.id).where(OperatorSession.id == current.session_id).with_for_update()
    )
    return SessionEnded() if held is None else current


async def prove_again(  # noqa: PLR0913 - what the proof needs, each on its own
    session: AsyncSession,
    in_use: SessionInUse,
    proof: SecondFactorProof,
    key: TotpEncryptionKey,
    new_token_hash: bytes,
    now: dt.datetime,
) -> SignedInOperator | SessionEnded | FreshProofRefused:
    """Use the code up, and write the instant of the proof and the new token on the session, on the
    caller's transaction."""
    current = await hold_session(session, in_use, now)
    if isinstance(current, SessionEnded):
        return current
    if not await use_second_factor(session, current.operator_id, proof, key, now):
        return FreshProofRefused()
    await session.execute(
        update(OperatorSession)
        .where(OperatorSession.id == current.session_id)
        .values(second_factor_proved_at=now, token_hash=new_token_hash)
    )
    return replace(current, second_factor_proved_at=now)
