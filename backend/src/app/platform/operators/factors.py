"""The second factors of an operator: stored, confirmed, checked and used up (ADR-0116).

The functions work on the caller's session and never commit. The caller holds the lock of the
operator's row, so of two requests with one code the second reads what the first left.
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from foundation_auth.second_factor import (
    EncryptedTotpSecret,
    RecoveryCodeRefused,
    TotpCodeAccepted,
    TotpCodeCheck,
    TotpEncryptionKey,
    check_totp_code,
    decrypt_totp_secret,
    encrypt_totp_secret,
    use_recovery_code,
)
from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.identifiers import new_identifier
from app.platform.operators.models import OperatorFactor, SecondFactor


@dataclass(frozen=True)
class SecondFactorProof:
    """What the person typed, and which kind of code they say it is."""

    second_factor: SecondFactor
    code: str = field(repr=False)


def totp_key_of(settings: Settings) -> TotpEncryptionKey:
    key = settings.operator_totp_key_bytes()
    assert key is not None  # noqa: S101 - the backoffice does not start without it
    return TotpEncryptionKey(key)


def check_authenticator(
    factor: OperatorFactor, key: TotpEncryptionKey, code: str, now: dt.datetime
) -> TotpCodeCheck:
    """Whether `code` is one of this authenticator, for a step after the last accepted one."""
    # `ck_operator_factors_data_follows_type` holds both.
    assert factor.encrypted_secret is not None  # noqa: S101
    assert factor.key_id is not None  # noqa: S101
    encrypted = EncryptedTotpSecret(factor.key_id, factor.encrypted_secret)
    secret = decrypt_totp_secret([key], factor.id, encrypted)
    return check_totp_code(secret, code, now, factor.last_accepted_step)


async def store_new_authenticator(
    session: AsyncSession,
    operator_id: uuid.UUID,
    secret: bytes,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> None:
    """Store an authenticator, not confirmed, in the place of one that never was."""
    await session.execute(delete(OperatorFactor).where(*_not_confirmed(operator_id)))
    factor_id = new_identifier()
    encrypted = encrypt_totp_secret(key, factor_id, secret)
    session.add(
        OperatorFactor(
            id=factor_id,
            operator_id=operator_id,
            type="totp",
            encrypted_secret=encrypted.encrypted_secret,
            key_id=encrypted.key_id,
            created_at=now,
        )
    )


async def confirm_new_authenticator(
    session: AsyncSession,
    operator_id: uuid.UUID,
    code: str,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> bool:
    """Whether `code` is a first code of the authenticator that awaits one, which it confirms."""
    factor = await session.scalar(select(OperatorFactor).where(*_not_confirmed(operator_id)))
    if factor is None:
        return False
    check = check_authenticator(factor, key, code, now)
    if not isinstance(check, TotpCodeAccepted):
        return False
    await session.execute(
        update(OperatorFactor)
        .where(OperatorFactor.id == factor.id)
        .values(last_accepted_step=check.step)
    )
    return True


async def replace_recovery_codes(
    session: AsyncSession, operator_id: uuid.UUID, code_hashes: Sequence[bytes], now: dt.datetime
) -> None:
    """Store a set of recovery codes in the place of the one before, used or not."""
    await session.execute(
        delete(OperatorFactor).where(
            OperatorFactor.operator_id == operator_id, OperatorFactor.type == "recovery_codes"
        )
    )
    session.add(
        OperatorFactor(
            id=new_identifier(),
            operator_id=operator_id,
            type="recovery_codes",
            recovery_code_hashes=list(code_hashes),
            created_at=now,
        )
    )


def confirmed_authenticators(operator_id: uuid.UUID) -> tuple[ColumnElement[bool], ...]:
    """The conditions of the authenticators that can sign the operator in."""
    return (
        OperatorFactor.operator_id == operator_id,
        OperatorFactor.type == "totp",
        OperatorFactor.last_accepted_step.is_not(None),
    )


def _not_confirmed(operator_id: uuid.UUID) -> tuple[ColumnElement[bool], ...]:
    return (
        OperatorFactor.operator_id == operator_id,
        OperatorFactor.type == "totp",
        OperatorFactor.last_accepted_step.is_(None),
    )


async def use_second_factor(
    session: AsyncSession,
    operator_id: uuid.UUID,
    proof: SecondFactorProof,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> bool:
    """Use the code up when it is right; a wrong one writes nothing."""
    match proof.second_factor:
        case "totp":
            return await _use_authenticator_code(session, operator_id, proof.code, key, now)
        case "recovery_code":
            return await _use_recovery_code(session, operator_id, proof.code)


async def _use_authenticator_code(
    session: AsyncSession,
    operator_id: uuid.UUID,
    code: str,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> bool:
    confirmed = await session.scalars(
        select(OperatorFactor)
        .where(*confirmed_authenticators(operator_id))
        .order_by(OperatorFactor.id)
    )
    for factor in confirmed.all():
        check = check_authenticator(factor, key, code, now)
        if isinstance(check, TotpCodeAccepted):
            await session.execute(
                update(OperatorFactor)
                .where(OperatorFactor.id == factor.id)
                .values(last_accepted_step=check.step)
            )
            return True
    return False


async def _use_recovery_code(session: AsyncSession, operator_id: uuid.UUID, code: str) -> bool:
    of_the_operator = (
        OperatorFactor.operator_id == operator_id,
        OperatorFactor.type == "recovery_codes",
    )
    unused = await session.scalar(
        select(OperatorFactor.recovery_code_hashes).where(*of_the_operator)
    )
    use = use_recovery_code(unused or (), code)
    if isinstance(use, RecoveryCodeRefused):
        return False
    await session.execute(
        update(OperatorFactor)
        .where(*of_the_operator)
        .values(recovery_code_hashes=list(use.remaining_hashes))
    )
    return True
