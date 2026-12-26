"""The operators' sessions: opened by a sign-in, read at each request, ended (ADR-0116, rule 10).

The functions work on the caller's session and never commit. A session that ends is deleted.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Final

from foundation_auth.sessions import SessionExpired, SessionLifetimes, session_state
from foundation_auth.tokens import hash_token
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.operators.models import (
    Operator,
    OperatorRole,
    OperatorSession,
    OperatorStatus,
    SecondFactor,
)

# The last use is written at most this late (ADR-0116): an idle delay of minutes needs it close.
LAST_USE_INTERVAL: Final = dt.timedelta(minutes=1)


@dataclass(frozen=True)
class SignedInOperator:
    """The operator of a usable session, with the role read now, and what the session is."""

    session_id: uuid.UUID
    operator_id: uuid.UUID
    email: str
    display_name: str
    role: OperatorRole
    second_factor_proved_at: dt.datetime
    expires_at: dt.datetime


@dataclass(frozen=True)
class NewSession:
    """How the session of a sign-in is made, and the token of the one the browser still has."""

    token_hash: bytes = field(repr=False)
    lifetimes: SessionLifetimes
    previous_token: str | None = field(repr=False)


async def open_session(
    session: AsyncSession,
    operator: Operator,
    new_session: NewSession,
    second_factor: SecondFactor,
    now: dt.datetime,
) -> SignedInOperator:
    """Add a session that starts at `now`, its second factor just proved, and end the one the
    browser had: a token never outlives a sign-in."""
    await end_session(session, new_session.previous_token)
    opened = OperatorSession(
        id=new_identifier(),
        operator_id=operator.id,
        token_hash=new_session.token_hash,
        second_factor=second_factor,
        created_at=now,
        last_seen_at=now,
        second_factor_proved_at=now,
        expires_at=new_session.lifetimes.expires_at(now),
    )
    session.add(opened)
    return _signed_in(operator, opened)


async def find_session(
    session: AsyncSession, token_value: str | None, lifetimes: SessionLifetimes, now: dt.datetime
) -> SignedInOperator | None:
    """The operator whose session has this token, or `None` for a token that is absent, malformed
    or unknown, a session past either expiry and an operator who is not active.

    It also writes the session's last use, when the one stored is `LAST_USE_INTERVAL` old."""
    token_hash = None if token_value is None else hash_token(token_value)
    if token_hash is None:
        return None
    row = (
        await session.execute(
            select(OperatorSession, Operator)
            .join(Operator, Operator.id == OperatorSession.operator_id)
            .where(
                OperatorSession.token_hash == token_hash, Operator.status == OperatorStatus.ACTIVE
            )
        )
    ).first()
    if row is None:
        return None
    current, operator = row
    state = session_state(
        lifetimes,
        now=now,
        expires_at=current.expires_at,
        last_seen_at=current.last_seen_at,
        last_seen_interval=LAST_USE_INTERVAL,
    )
    if isinstance(state, SessionExpired):
        return None
    signed_in = _signed_in(operator, current)
    if state.touch:
        # A slower request that started before never moves the instant backward.
        await session.execute(
            update(OperatorSession)
            .where(OperatorSession.id == current.id, OperatorSession.last_seen_at < now)
            .values(last_seen_at=now)
        )
    return signed_in


async def end_session(session: AsyncSession, token_value: str | None) -> None:
    """Delete the session of a token; none, or one already ended, is not an error."""
    token_hash = None if token_value is None else hash_token(token_value)
    if token_hash is None:
        return
    # Two statements: a delete by the token that waits for a fresh proof would find it renewed and
    # delete nothing.
    session_id = await session.scalar(
        select(OperatorSession.id).where(OperatorSession.token_hash == token_hash)
    )
    if session_id is not None:
        await session.execute(delete(OperatorSession).where(OperatorSession.id == session_id))


def _signed_in(operator: Operator, current: OperatorSession) -> SignedInOperator:
    return SignedInOperator(
        session_id=current.id,
        operator_id=operator.id,
        email=operator.email,
        display_name=operator.display_name,
        role=OperatorRole(operator.role),
        second_factor_proved_at=current.second_factor_proved_at,
        expires_at=current.expires_at,
    )
