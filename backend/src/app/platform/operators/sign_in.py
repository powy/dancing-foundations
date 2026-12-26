"""An operator signs in: the password, then the second factor (ADR-0116, rule 8; BKO-D45).

The functions work on the caller's session and never commit. The password is checked by the caller
between `find_credential` and `start_sign_in`, with no transaction open (ADR-0009). Between the
two steps the server holds a row of `operator_pending_sign_ins`, which is no session.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field

from foundation_auth.second_factor import TotpEncryptionKey
from foundation_auth.tokens import hash_token
from sqlalchemy import Select, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.audit.api import (
    ACCESS_OPERATOR_SIGNED_IN,
    SecondFactorDetails,
    Target,
    operator_actor,
    record_event,
)
from app.platform.operators.factors import SecondFactorProof, use_second_factor
from app.platform.operators.models import (
    Operator,
    OperatorCredential,
    OperatorPendingSignIn,
    OperatorStatus,
)
from app.platform.operators.sessions import NewSession, SignedInOperator, open_session

PENDING_SIGN_IN_LIFETIME = dt.timedelta(minutes=5)


@dataclass(frozen=True)
class OperatorPassword:
    """The password of an active operator, as stored."""

    operator_id: uuid.UUID
    password_hash: str = field(repr=False)


@dataclass(frozen=True)
class SecondFactorAwaited:
    """The pending sign-in is written: its token opens the second step."""


@dataclass(frozen=True)
class CredentialNoLongerValid:
    """The password was replaced or the operator suspended while it was checked: nothing was
    written."""


@dataclass(frozen=True)
class NoPendingSignIn:
    """No sign-in awaits its second factor under this token: unknown, used, too old, or its
    operator is no longer active."""


@dataclass(frozen=True)
class IncorrectSecondFactor:
    """The code is wrong or already used; the pending sign-in stays."""


async def find_credential(session: AsyncSession, address: str) -> OperatorPassword | None:
    """The password of the active operator with this normalized address, or `None`."""
    row = (
        await session.execute(
            select(Operator.id, OperatorCredential.password_hash)
            .join(OperatorCredential, OperatorCredential.operator_id == Operator.id)
            .where(Operator.email == address, Operator.status == OperatorStatus.ACTIVE)
        )
    ).first()
    return None if row is None else OperatorPassword(row.id, row.password_hash)


async def start_sign_in(
    session: AsyncSession,
    verified: OperatorPassword,
    new_hash: str | None,
    token_hash: bytes,
    now: dt.datetime,
) -> SecondFactorAwaited | CredentialNoLongerValid:
    """Hold the sign-in of an operator whose password was right, if it still is theirs.

    The lock of the operator's row makes this step and a change of the password or the status wait
    for each other. `new_hash` replaces a hash made with other parameters than the settings'. Of
    two sign-ins that replace it at the same time the second is refused, since a new hash of the
    same password looks like another password: signing in again works.
    """
    active = await session.scalar(
        select(Operator.id)
        .where(Operator.id == verified.operator_id, Operator.status == OperatorStatus.ACTIVE)
        .with_for_update()
    )
    # A statement of its own, so that it reads what the lock waited for.
    stored_hash = await session.scalar(
        select(OperatorCredential.password_hash).where(
            OperatorCredential.operator_id == verified.operator_id
        )
    )
    if active is None or stored_hash != verified.password_hash:
        return CredentialNoLongerValid()
    if new_hash is not None:
        await session.execute(
            update(OperatorCredential)
            .where(OperatorCredential.operator_id == verified.operator_id)
            .values(password_hash=new_hash, updated_at=now)
        )
    session.add(
        OperatorPendingSignIn(
            id=new_identifier(),
            operator_id=verified.operator_id,
            token_hash=token_hash,
            created_at=now,
            expires_at=now + PENDING_SIGN_IN_LIFETIME,
        )
    )
    return SecondFactorAwaited()


async def find_signing_in_operator(
    session: AsyncSession, pending_token: str | None, now: dt.datetime
) -> uuid.UUID | None:
    """Whose second factor is awaited under this token, to count the attempt before the code is
    checked. `complete_sign_in` decides again, with the operator's row locked."""
    pending_hash = None if pending_token is None else hash_token(pending_token)
    if pending_hash is None:
        return None
    operator_id: uuid.UUID | None = await session.scalar(_pending_operator(pending_hash, now))
    return operator_id


async def complete_sign_in(  # noqa: PLR0913 - what the second step needs, each on its own
    session: AsyncSession,
    pending_token: str | None,
    proof: SecondFactorProof,
    key: TotpEncryptionKey,
    new_session: NewSession,
    now: dt.datetime,
) -> SignedInOperator | NoPendingSignIn | IncorrectSecondFactor:
    """Use the code and the pending sign-in up, and open the session that takes its place."""
    pending_hash = None if pending_token is None else hash_token(pending_token)
    if pending_hash is None:
        return NoPendingSignIn()
    operator = await _signing_in_operator(session, pending_hash, now)
    if operator is None:
        return NoPendingSignIn()
    if not await use_second_factor(session, operator.id, proof, key, now):
        return IncorrectSecondFactor()
    await session.execute(
        delete(OperatorPendingSignIn).where(OperatorPendingSignIn.token_hash == pending_hash)
    )
    signed_in = await open_session(session, operator, new_session, proof.second_factor, now)
    # Not a change an operator's reader compares versions for: `version` stays.
    await session.execute(
        update(Operator).where(Operator.id == operator.id).values(last_sign_in_at=now)
    )
    await record_event(
        session,
        ACCESS_OPERATOR_SIGNED_IN,
        operator_actor(operator.id),
        None,
        Target("operator", operator.id),
        SecondFactorDetails(second_factor=proof.second_factor),
        now,
    )
    return signed_in


def _pending_operator(pending_hash: bytes, now: dt.datetime) -> Select[uuid.UUID]:
    return select(OperatorPendingSignIn.operator_id).where(
        OperatorPendingSignIn.token_hash == pending_hash, OperatorPendingSignIn.expires_at > now
    )


async def _signing_in_operator(
    session: AsyncSession, pending_hash: bytes, now: dt.datetime
) -> Operator | None:
    """The active operator of a usable pending sign-in, their row locked until the end."""
    pending = _pending_operator(pending_hash, now)
    operator: Operator | None = await session.scalar(
        select(Operator)
        .where(Operator.id.in_(pending), Operator.status == OperatorStatus.ACTIVE)
        .with_for_update()
    )
    # Read again once the lock is held: a request that held it before may have used the pending
    # sign-in, which the statement that waited cannot see.
    if operator is None or await session.scalar(pending) is None:
        return None
    return operator
