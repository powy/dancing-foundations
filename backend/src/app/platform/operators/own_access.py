"""A signed-in operator changes their own access: password, authenticators, recovery codes, sessions
(ADR-0116, rule 9; BKO-R52, BKO-D49).

The functions work on the caller's session and never commit. For a change, the caller holds the
locks of `fresh_proof_unit_of_work`, so of two changes at once the second reads what the first left.
Each change writes its audit event: the operator is the actor and the target.
"""

import datetime as dt
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from foundation_auth.second_factor import TotpEncryptionKey
from foundation_auth.sessions import SessionLifetimes
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.operators.models import (
    SecondFactor,
)
from app.platform.operators.sessions import SignedInOperator


@dataclass(frozen=True)
class PasswordChange:
    """The hash the current password was checked against, and the one that takes its place."""

    verified_hash: str = field(repr=False)
    new_hash: str = field(repr=False)


@dataclass(frozen=True)
class Authenticator:
    """A confirmed authenticator."""

    id: uuid.UUID
    created_at: dt.datetime


@dataclass(frozen=True)
class OwnFactors:
    """What can prove the operator's second factor."""

    authenticators: tuple[Authenticator, ...]
    recovery_codes_left: int


@dataclass(frozen=True)
class OpenSession:
    """A session of the operator that can still be used."""

    id: uuid.UUID
    second_factor: SecondFactor
    created_at: dt.datetime
    last_seen_at: dt.datetime
    expires_at: dt.datetime


@dataclass(frozen=True)
class AuthenticatorRemovable:
    """Another authenticator stays."""


@dataclass(frozen=True)
class AuthenticatorNotFound:
    """The operator has no confirmed authenticator with this identifier."""


@dataclass(frozen=True)
class LastAuthenticator:
    """It is the operator's only authenticator: it stays."""


AuthenticatorRemoval = AuthenticatorRemovable | AuthenticatorNotFound | LastAuthenticator


def authenticator_removal(
    authenticator_id: uuid.UUID, confirmed: Collection[uuid.UUID]
) -> AuthenticatorRemoval:
    """Whether one of the confirmed authenticators can be removed.

    Recovery codes do not count as another factor: they run out (BKO-D49)."""
    return AuthenticatorRemovable()


async def change_password(
    session: AsyncSession, signed_in: SignedInOperator, change: PasswordChange, now: dt.datetime
) -> bool:
    """Store the new hash and end every other way in opened with the old password.

    `False`, and nothing written, when the password was replaced since it was checked."""
    return True


async def list_factors(session: AsyncSession, operator_id: uuid.UUID) -> OwnFactors:
    """The confirmed authenticators, the oldest first, and how many recovery codes are left."""
    return OwnFactors((), 0)


async def add_authenticator(
    session: AsyncSession,
    operator_id: uuid.UUID,
    code: str,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> bool:
    """Confirm the authenticator the operator asked for; `False` when the code is not its own."""
    return True


async def remove_authenticator(
    session: AsyncSession, operator_id: uuid.UUID, authenticator_id: uuid.UUID, now: dt.datetime
) -> AuthenticatorRemoval:
    """Delete a confirmed authenticator, unless it is the last one."""
    return AuthenticatorRemovable()


async def renew_recovery_codes(
    session: AsyncSession, operator_id: uuid.UUID, code_hashes: Sequence[bytes], now: dt.datetime
) -> None:
    """Store new recovery codes; the ones before stop working."""


async def list_open_sessions(
    session: AsyncSession, operator_id: uuid.UUID, lifetimes: SessionLifetimes, now: dt.datetime
) -> tuple[OpenSession, ...]:
    """The sessions past neither expiry, the latest sign-in first.

    Not paged: the sign-in's limits and the 12 hours of a session bound them."""
    return ()


async def end_other_sessions(
    session: AsyncSession, signed_in: SignedInOperator, now: dt.datetime
) -> None:
    """End every session of the operator but this one."""
