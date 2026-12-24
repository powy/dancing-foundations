"""Re-authentication by a code sent to the account's address (ADR-0070, point 1).

It is for an account that has no password; one that has a password is refused here and asked for
it. A request stores one code and asks for one email; the code, given back in the session that
asked for it, makes that session's proof of identity recent.

The code is short, since a person types it: how it is made and hashed, and what protects it, is in
`contract/stored-formats.md`. The caller limits both services (ADR-0085).

The services receive the session of the caller's transaction and never commit (ADR-0072); the
email goes through a port the application implements. Both take the row of the account first, so
the requests of one account run one after the other. A business outcome the caller handles on
purpose is returned, never raised (ADR-0091).
"""

import datetime as dt
import hmac
import uuid
from dataclasses import dataclass, field
from typing import Final, Protocol

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.reauthentication import (
    CurrentSession,
    Reauthenticated,
    ReauthenticationRefused,
    find_password_hash,
    record_reauthentication,
    record_reauthentication_failed,
)
from foundation_auth.sign_in import Occasion
from foundation_auth.sign_up import ACTIVE
from foundation_auth.tables import accounts, auth_tokens
from foundation_auth.tokens import hash_code, issue_code

REAUTHENTICATION_CODE_PURPOSE: Final = "reauthentication_code"
EMAIL_CODE_METHOD_DETAILS: Final = {"method": "email_code"}
DEFAULT_REAUTHENTICATION_CODE_LIFETIME: Final = dt.timedelta(minutes=10)


@dataclass(frozen=True)
class ReauthenticationCodeEmail:
    """The email to the account's address: it carries the code."""

    recipient: str
    language: str
    code: str

    def __repr__(self) -> str:
        # The code is a secret that stays out of logs and failed assertions.
        return (
            "ReauthenticationCodeEmail(recipient=<redacted>, "
            f"language={self.language!r}, code=<redacted>)"
        )


class ReauthenticationCodeEmailPort(Protocol):
    """What the application provides: write the email in the caller's transaction."""

    async def queue(self, session: AsyncSession, email: ReauthenticationCodeEmail) -> None: ...


@dataclass(frozen=True)
class CodeSent:
    """A code is stored and its email queued."""


@dataclass(frozen=True)
class PasswordRequired:
    """The account has a password: that is what proves its identity, not a code."""


@dataclass(frozen=True)
class AccountNotActive:
    """The account stopped being active since the session was read."""


CodeRequestOutcome = CodeSent | PasswordRequired | AccountNotActive
CodeCheckOutcome = Reauthenticated | ReauthenticationRefused | PasswordRequired | AccountNotActive


async def _lock_account_address(
    session: AsyncSession, account_id: uuid.UUID
) -> str | PasswordRequired | AccountNotActive:
    """The address of an account that may use a code, its row locked until the transaction ends."""
    # `FOR NO KEY UPDATE`: the rows that refer to the account can still be written.
    address: str | None = await session.scalar(
        select(accounts.c.email)
        .where(accounts.c.id == account_id, accounts.c.status == ACTIVE)
        .with_for_update(key_share=True)
    )
    if address is None:
        return AccountNotActive()
    if await find_password_hash(session, account_id) is not None:
        return PasswordRequired()
    return address


async def request_reauthentication_code(  # noqa: PLR0913 - the request, its instant and lifetime
    session: AsyncSession,
    port: ReauthenticationCodeEmailPort,
    current: CurrentSession,
    language: str,
    now: dt.datetime,
    lifetime: dt.timedelta = DEFAULT_REAUTHENTICATION_CODE_LIFETIME,
) -> CodeRequestOutcome:
    """Store a code for the session and queue its email; the account's earlier codes are spent."""
    address = await _lock_account_address(session, current.account_id)
    if not isinstance(address, str):
        return address
    await session.execute(
        update(auth_tokens)
        .where(
            auth_tokens.c.account_id == current.account_id,
            auth_tokens.c.purpose == REAUTHENTICATION_CODE_PURPOSE,
            auth_tokens.c.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    row_id = uuid.uuid7()
    code = issue_code()
    await session.execute(
        insert(auth_tokens).values(
            id=row_id,
            purpose=REAUTHENTICATION_CODE_PURPOSE,
            token_hash=hash_code(current.session_id, row_id, code),
            account_id=current.account_id,
            email=address,
            language=None,
            created_at=now,
            expires_at=now + lifetime,
        )
    )
    await port.queue(
        session, ReauthenticationCodeEmail(recipient=address, language=language, code=code)
    )
    return CodeSent()


@dataclass(frozen=True)
class SubmittedCode:
    """The code a person typed, in the session of the request."""

    current: CurrentSession
    code: str = field(repr=False)


async def reauthenticate_with_code(
    session: AsyncSession, submitted: SubmittedCode, occasion: Occasion
) -> CodeCheckOutcome:
    """Spend the code and record the proof, or write the log line of the refusal.

    The caller commits every outcome: a refusal has its log line to keep.
    """
    current = submitted.current
    address = await _lock_account_address(session, current.account_id)
    if not isinstance(address, str):
        return address
    # At most one row: asking for a code spends the earlier ones, under the lock taken above.
    usable = (
        await session.execute(
            select(auth_tokens.c.id, auth_tokens.c.token_hash).where(
                auth_tokens.c.account_id == current.account_id,
                auth_tokens.c.purpose == REAUTHENTICATION_CODE_PURPOSE,
                auth_tokens.c.consumed_at.is_(None),
                auth_tokens.c.expires_at > occasion.now,
                # The code went to the address the account has now.
                auth_tokens.c.email == address,
            )
        )
    ).one_or_none()
    if usable is None or not hmac.compare_digest(
        usable.token_hash, hash_code(current.session_id, usable.id, submitted.code)
    ):
        return await record_reauthentication_failed(
            session, current, occasion, EMAIL_CODE_METHOD_DETAILS
        )
    await session.execute(
        update(auth_tokens).where(auth_tokens.c.id == usable.id).values(consumed_at=occasion.now)
    )
    return await record_reauthentication(session, current, occasion, EMAIL_CODE_METHOD_DETAILS)
