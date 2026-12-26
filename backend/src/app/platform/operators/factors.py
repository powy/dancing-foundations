"""The second factors of an operator, checked and used up (ADR-0116).

The functions work on the caller's session and never commit. The caller holds the lock of the
operator's row, so of two requests with one code the second reads what the first left.
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field

from foundation_auth.second_factor import (
    EncryptedTotpSecret,
    RecoveryCodeRefused,
    TotpCodeAccepted,
    TotpCodeCheck,
    TotpEncryptionKey,
    check_totp_code,
    decrypt_totp_secret,
    use_recovery_code,
)
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.operators.models import OperatorFactor, SecondFactor


@dataclass(frozen=True)
class SecondFactorProof:
    """What the person typed, and which kind of code they say it is."""

    second_factor: SecondFactor
    code: str = field(repr=False)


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
        .where(
            OperatorFactor.operator_id == operator_id,
            OperatorFactor.type == "totp",
            OperatorFactor.last_accepted_step.is_not(None),
        )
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
