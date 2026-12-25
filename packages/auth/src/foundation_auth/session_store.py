"""The `sessions` table's statements: start a session and end one.

The functions receive the session of the caller's transaction and never commit (ADR-0072). Only
the hash of a token is stored; the decisions about expiry are `sessions.py`'s.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.activity import record_activity
from foundation_auth.sessions import (
    BEARER_TRANSPORT,
    COOKIE_TRANSPORT,
    SessionLifetimes,
    Transport,
)
from foundation_auth.tables import sessions
from foundation_auth.tokens import IssuedToken, hash_token, issue_token


@dataclass(frozen=True)
class StartedSession:
    token: IssuedToken
    expires_at: dt.datetime


@dataclass(frozen=True)
class BearerClient:
    """The client a bearer session is issued to, by the name it gave (ADR-0107).

    The name is the platform and device model, already validated by the caller: text to show in a
    list of sessions, never an identifier of the device.
    """

    name: str


async def start_session(
    session: AsyncSession,
    *,
    account_id: uuid.UUID,
    now: dt.datetime,
    lifetimes: SessionLifetimes,
    bearer_client: BearerClient | None = None,
) -> StartedSession:
    """Store a new session for the account and return the token to send, once.

    It is a bearer session when `bearer_client` says which client it is issued to, else a cookie
    session, which has no client name.
    """
    token = issue_token()
    expires_at = lifetimes.expires_at(now)
    await session.execute(
        insert(sessions).values(
            id=uuid.uuid7(),
            account_id=account_id,
            token_hash=token.token_hash,
            transport=COOKIE_TRANSPORT if bearer_client is None else BEARER_TRANSPORT,
            client_name=None if bearer_client is None else bearer_client.name,
            aal=1,
            created_at=now,
            last_seen_at=now,
            reauthenticated_at=now,
            expires_at=expires_at,
        )
    )
    # A sign-in is activity: it also cancels a warning of inactivity (C08).
    await record_activity(session, account_id, now)
    return StartedSession(token=token, expires_at=expires_at)


async def end_session(
    session: AsyncSession, token_value: str, *, transport: Transport = COOKIE_TRANSPORT
) -> uuid.UUID | None:
    """Delete the session a token stands for (ADR-0018: deletion at logout).

    Returns the account it belonged to, or `None` when no session has that token: a token that is
    unknown, malformed, already ended or sent on the other transport is not an error, since the
    person's aim is reached. The session is deleted whether or not it had expired.
    """
    token_hash = hash_token(token_value)
    if token_hash is None:
        return None
    ended: uuid.UUID | None = await session.scalar(
        delete(sessions)
        .where(sessions.c.token_hash == token_hash, sessions.c.transport == transport)
        .returning(sessions.c.account_id)
    )
    return ended


async def end_other_sessions(
    session: AsyncSession, account_id: uuid.UUID, *, kept_session_id: uuid.UUID
) -> None:
    """Delete every session of the account but one, whatever their transport."""
    await session.execute(
        delete(sessions).where(
            sessions.c.account_id == account_id, sessions.c.id != kept_session_id
        )
    )


async def end_all_sessions(session: AsyncSession, account_id: uuid.UUID) -> int:
    """Delete every session of the account, and no other account's; how many were deleted."""
    ended = await session.execute(
        delete(sessions).where(sessions.c.account_id == account_id).returning(sessions.c.id)
    )
    return len(ended.all())
