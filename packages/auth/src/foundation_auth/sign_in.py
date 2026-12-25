"""Sign in with a password, and sign out (C02, ADR-0018, ADR-0019).

Signing in takes two units of work with the hash between them (ADR-0009): `find_local_credential`
reads, the caller verifies the password with no transaction open, then `record_sign_in` or
`record_sign_in_failed` writes. The services receive the session of the caller's transaction and
never commit (ADR-0072).

A wrong password, an address with no account and an account that may not sign in are one and the
same outcome for the caller (`SignInRefused`), so the answer tells nobody which it was. The log
line `auth.sign_in_failed` is the only place the difference could be told, and it does not tell it
either: its details hold the method only.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Final

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.session_store import (
    BearerClient,
    StartedSession,
    end_all_sessions,
    end_session,
    start_session,
)
from foundation_auth.sessions import COOKIE_TRANSPORT, SessionLifetimes, Transport
from foundation_auth.sign_up import ACCOUNT_ACTOR, ACCOUNT_TARGET, ACTIVE, LOCAL_ISSUER
from foundation_auth.tables import accounts, auth_events, credentials, sign_in_methods
from foundation_auth.tokens import hash_token

SIGN_IN_SUCCEEDED: Final = "auth.sign_in_succeeded"
SIGN_IN_FAILED: Final = "auth.sign_in_failed"
SIGN_OUT: Final = "auth.sign_out"
SIGN_OUT_EVERYWHERE: Final = "auth.sign_out_everywhere"
LOCAL_METHOD_DETAILS: Final = {"method": "local"}


@dataclass(frozen=True)
class LocalCredential:
    """The password of an account, as stored; it never reaches a log."""

    account_id: uuid.UUID
    method_id: uuid.UUID
    password_hash: str = field(repr=False)
    may_sign_in: bool


async def find_local_credential(session: AsyncSession, address: str) -> LocalCredential | None:
    """The local credential of the account with this normalized address, or `None`."""
    row = (
        await session.execute(
            select(
                accounts.c.id,
                accounts.c.status,
                sign_in_methods.c.id.label("method_id"),
                credentials.c.password_hash,
            )
            .join(sign_in_methods, sign_in_methods.c.account_id == accounts.c.id)
            .join(credentials, credentials.c.sign_in_method_id == sign_in_methods.c.id)
            .where(accounts.c.email == address, sign_in_methods.c.issuer == LOCAL_ISSUER)
        )
    ).first()
    if row is None:
        return None
    return LocalCredential(
        account_id=row.id,
        method_id=row.method_id,
        password_hash=row.password_hash,
        may_sign_in=row.status == ACTIVE,
    )


@dataclass(frozen=True)
class SignedIn:
    """The password was right: the token of `started` goes to the client once."""

    account_id: uuid.UUID
    started: StartedSession


@dataclass(frozen=True)
class SignInRefused:
    """Not signed in: wrong password, unknown address or an account that may not sign in."""


SignInOutcome = SignedIn | SignInRefused


@dataclass(frozen=True)
class Occasion:
    """When and in which request something happened, for the log line."""

    now: dt.datetime
    request_id: str | None


@dataclass(frozen=True)
class OpenSession:
    """How the session of a sign-in is made: its lifetimes, the cookie session it replaces if any,
    and the client it is issued to when it is a bearer session (`None`: a cookie session)."""

    lifetimes: SessionLifetimes
    previous_token: str | None
    bearer_client: BearerClient | None = None


async def _write_event(
    session: AsyncSession,
    occasion: Occasion,
    action: str,
    account_id: uuid.UUID | None,
    details: dict[str, str],
) -> None:
    await session.execute(
        insert(auth_events).values(
            id=uuid.uuid7(),
            occurred_at=occasion.now,
            actor_type=ACCOUNT_ACTOR,
            actor_id=account_id,
            action=action,
            target_type=ACCOUNT_TARGET if account_id is not None else None,
            target_id=account_id,
            details=details,
            request_id=occasion.request_id,
        )
    )


async def record_sign_in(
    session: AsyncSession,
    credential: LocalCredential,
    new_hash: str | None,
    occasion: Occasion,
    opening: OpenSession,
) -> SignedIn:
    """Write a successful sign-in: the session, replaced hash if due, and the log line.

    The session of `opening.previous_token`, the one a cookie carried, is ended, so a token never
    outlives a sign-in (ADR-0018: rotation at login). `new_hash` replaces the stored hash only
    while that one is still the one that was verified, so two sign-ins at once cannot write an
    older hash over a newer one.
    """
    if opening.previous_token is not None:
        await end_session(session, opening.previous_token)
    if new_hash is not None:
        await session.execute(
            update(credentials)
            .where(
                credentials.c.sign_in_method_id == credential.method_id,
                credentials.c.password_hash == credential.password_hash,
            )
            .values(password_hash=new_hash)
        )
    started = await start_session(
        session,
        account_id=credential.account_id,
        now=occasion.now,
        lifetimes=opening.lifetimes,
        bearer_client=opening.bearer_client,
    )
    await _write_event(
        session, occasion, SIGN_IN_SUCCEEDED, credential.account_id, LOCAL_METHOD_DETAILS
    )
    return SignedIn(account_id=credential.account_id, started=started)


async def record_sign_in_failed(
    session: AsyncSession,
    credential: LocalCredential | None,
    occasion: Occasion,
) -> SignInRefused:
    """Write the log line of a refused sign-in; `credential` is `None` for an unknown address."""
    await _write_event(
        session,
        occasion,
        SIGN_IN_FAILED,
        None if credential is None else credential.account_id,
        LOCAL_METHOD_DETAILS,
    )
    return SignInRefused()


async def sign_out(
    session: AsyncSession,
    token_value: str | None,
    occasion: Occasion,
    *,
    transport: Transport = COOKIE_TRANSPORT,
) -> bool:
    """End the session of a request on the server; whether one was ended.

    No session, or one already ended, is not an error: the person is signed out either way, and
    only a session that was ended writes the log line.
    """
    if token_value is None or hash_token(token_value) is None:
        return False
    account_id = await end_session(session, token_value, transport=transport)
    if account_id is None:
        return False
    await _write_event(session, occasion, SIGN_OUT, account_id, {})
    return True


async def sign_out_everywhere(
    session: AsyncSession, account_id: uuid.UUID, occasion: Occasion
) -> int:
    """End every session of the account on the server, the caller's included; how many ended.

    The caller has found the account from a usable session of the request. The log line is
    written only when a session was ended.
    """
    ended = await end_all_sessions(session, account_id)
    if ended > 0:
        await _write_event(session, occasion, SIGN_OUT_EVERYWHERE, account_id, {})
    return ended
