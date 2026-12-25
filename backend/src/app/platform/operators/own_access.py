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
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.audit.api import (
    ACCESS_OPERATOR_AUTHENTICATOR_ADDED,
    ACCESS_OPERATOR_AUTHENTICATOR_REMOVED,
    ACCESS_OPERATOR_PASSWORD_CHANGED,
    ACCESS_OPERATOR_RECOVERY_CODES_REPLACED,
    ACCESS_OPERATOR_SESSIONS_REVOKED,
)
from app.platform.operators.enrollment import IncorrectCode, record_own_access_event
from app.platform.operators.factors import (
    confirm_new_authenticator,
    confirmed_authenticators,
    replace_recovery_codes,
)
from app.platform.operators.models import (
    OperatorCredential,
    OperatorFactor,
    OperatorPendingSignIn,
    OperatorSession,
    SecondFactor,
)
from app.platform.operators.sessions import SignedInOperator
from app.platform.operators.sign_in import CredentialNoLongerValid


@dataclass(frozen=True)
class PasswordChange:
    """The hash the current password was checked against, and the one that takes its place."""

    verified_hash: str = field(repr=False)
    new_hash: str = field(repr=False)


@dataclass(frozen=True)
class PasswordChanged:
    """The new hash is stored; this session is the only one left."""


@dataclass(frozen=True)
class AuthenticatorAdded:
    """The authenticator proves the second factor from now on."""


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
class AuthenticatorRemoved:
    """The authenticator is deleted."""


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
    if authenticator_id not in confirmed:
        return AuthenticatorNotFound()
    return AuthenticatorRemovable() if len(confirmed) > 1 else LastAuthenticator()


async def change_password(
    session: AsyncSession, signed_in: SignedInOperator, change: PasswordChange, now: dt.datetime
) -> PasswordChanged | CredentialNoLongerValid:
    """Store the new hash and end every other way in opened with the old password.

    Nothing is written when the password was replaced since it was checked."""
    changed = await session.scalar(
        update(OperatorCredential)
        .where(
            OperatorCredential.operator_id == signed_in.operator_id,
            OperatorCredential.password_hash == change.verified_hash,
        )
        .values(password_hash=change.new_hash, updated_at=now)
        .returning(OperatorCredential.operator_id)
    )
    if changed is None:
        return CredentialNoLongerValid()
    await _delete_other_sessions(session, signed_in)
    await session.execute(
        delete(OperatorPendingSignIn).where(
            OperatorPendingSignIn.operator_id == signed_in.operator_id
        )
    )
    await record_own_access_event(
        session, ACCESS_OPERATOR_PASSWORD_CHANGED, signed_in.operator_id, now
    )
    return PasswordChanged()


async def list_factors(session: AsyncSession, operator_id: uuid.UUID) -> OwnFactors:
    """The confirmed authenticators, the oldest first, and how many recovery codes are left."""
    authenticators = await session.execute(
        select(OperatorFactor.id, OperatorFactor.created_at)
        .where(*confirmed_authenticators(operator_id))
        .order_by(OperatorFactor.created_at, OperatorFactor.id)
    )
    codes_left = await session.scalar(
        select(func.cardinality(OperatorFactor.recovery_code_hashes)).where(
            OperatorFactor.operator_id == operator_id, OperatorFactor.type == "recovery_codes"
        )
    )
    return OwnFactors(
        tuple(Authenticator(row.id, row.created_at) for row in authenticators), codes_left or 0
    )


async def add_authenticator(
    session: AsyncSession,
    operator_id: uuid.UUID,
    code: str,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> AuthenticatorAdded | IncorrectCode:
    """Confirm, with a first code, the authenticator the operator asked for."""
    if not await confirm_new_authenticator(session, operator_id, code, key, now):
        return IncorrectCode()
    await record_own_access_event(session, ACCESS_OPERATOR_AUTHENTICATOR_ADDED, operator_id, now)
    return AuthenticatorAdded()


async def remove_authenticator(
    session: AsyncSession, operator_id: uuid.UUID, authenticator_id: uuid.UUID, now: dt.datetime
) -> AuthenticatorRemoved | AuthenticatorNotFound | LastAuthenticator:
    """Delete a confirmed authenticator, unless it is the last one."""
    confirmed = await session.scalars(
        select(OperatorFactor.id).where(*confirmed_authenticators(operator_id))
    )
    removal = authenticator_removal(authenticator_id, frozenset(confirmed))
    if not isinstance(removal, AuthenticatorRemovable):
        return removal
    await session.execute(delete(OperatorFactor).where(OperatorFactor.id == authenticator_id))
    await record_own_access_event(session, ACCESS_OPERATOR_AUTHENTICATOR_REMOVED, operator_id, now)
    return AuthenticatorRemoved()


async def renew_recovery_codes(
    session: AsyncSession, operator_id: uuid.UUID, code_hashes: Sequence[bytes], now: dt.datetime
) -> None:
    """Store new recovery codes; the ones before stop working."""
    await replace_recovery_codes(session, operator_id, code_hashes, now)
    await record_own_access_event(
        session, ACCESS_OPERATOR_RECOVERY_CODES_REPLACED, operator_id, now
    )


async def list_open_sessions(
    session: AsyncSession, operator_id: uuid.UUID, lifetimes: SessionLifetimes, now: dt.datetime
) -> tuple[OpenSession, ...]:
    """The sessions past neither expiry, the latest sign-in first.

    Not paged: the sign-in's limits and the 12 hours of a session bound them."""
    rows = await session.scalars(
        select(OperatorSession)
        .where(
            OperatorSession.operator_id == operator_id,
            OperatorSession.expires_at > now,
            OperatorSession.last_seen_at > now - lifetimes.idle,
        )
        .order_by(OperatorSession.created_at.desc(), OperatorSession.id)
    )
    return tuple(
        OpenSession(row.id, row.second_factor, row.created_at, row.last_seen_at, row.expires_at)
        for row in rows
    )


async def end_other_sessions(
    session: AsyncSession, signed_in: SignedInOperator, now: dt.datetime
) -> None:
    """End every session of the operator but this one."""
    await _delete_other_sessions(session, signed_in)
    await record_own_access_event(
        session, ACCESS_OPERATOR_SESSIONS_REVOKED, signed_in.operator_id, now
    )


async def _delete_other_sessions(session: AsyncSession, signed_in: SignedInOperator) -> None:
    await session.execute(
        delete(OperatorSession).where(
            OperatorSession.operator_id == signed_in.operator_id,
            OperatorSession.id != signed_in.session_id,
        )
    )
