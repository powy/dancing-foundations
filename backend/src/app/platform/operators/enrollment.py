"""An invited operator enrolls: the invitation, the authenticator, the recovery codes (ADR-0116).

Every function works on the caller's session and never commits. The two secrets of an invitation are
used up together by its acceptance, which puts the hash of a new token, the enrollment's, in the
place of the link's: the row then stands for the enrollment, which ends when the authenticator is
confirmed or `ENROLLMENT_LIFETIME` after the acceptance (BKO-D44).
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from foundation_auth.second_factor import (
    EncryptedTotpSecret,
    TotpCodeRefused,
    TotpEncryptionKey,
    check_totp_code,
    decrypt_totp_secret,
    encrypt_totp_secret,
    hash_enrollment_code,
)
from foundation_auth.tokens import hash_token
from sqlalchemy import ColumnElement, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.audit.api import (
    ACCESS_OPERATOR_ENROLLED,
    ACCESS_OPERATOR_INVITATION_ACCEPTED,
    AuditAction,
    NoDetails,
    Target,
    operator_actor,
    record_event,
)
from app.platform.operators.models import (
    Operator,
    OperatorCredential,
    OperatorFactor,
    OperatorInvitation,
    OperatorStatus,
)

ENROLLMENT_LIFETIME = dt.timedelta(minutes=30)


@dataclass(frozen=True)
class InvitationSecrets:
    """What the person sends: the token of the emailed link and the enrollment code."""

    token: str = field(repr=False)
    enrollment_code: str = field(repr=False)


@dataclass(frozen=True)
class InvitationAccepted:
    """The password is stored and the enrollment open; the operator still cannot sign in."""


@dataclass(frozen=True)
class InvitationNotUsable:
    """The link or the code is unknown, used, revoked or expired: nothing says which."""


@dataclass(frozen=True)
class AuthenticatorReplaced:
    """The new secret is stored, not confirmed; `email` names the operator in their application."""

    email: str


@dataclass(frozen=True)
class OperatorEnrolled:
    """The operator is active and the recovery codes are stored."""


@dataclass(frozen=True)
class NoEnrollment:
    """No open enrollment has this token: unknown, finished or too old."""


@dataclass(frozen=True)
class IncorrectCode:
    """The code is not one of the authenticator, or there is no authenticator yet."""


async def invitation_is_usable(
    session: AsyncSession, secrets: InvitationSecrets, now: dt.datetime
) -> bool:
    """Whether both secrets open one usable invitation: read before the password is hashed."""
    usable = _usable_invitation(secrets, now)
    if usable is None:
        return False
    return await session.scalar(select(OperatorInvitation.id).where(*usable)) is not None


async def accept_invitation(
    session: AsyncSession,
    secrets: InvitationSecrets,
    password_hash: str,
    enrollment_token_hash: bytes,
    now: dt.datetime,
) -> InvitationAccepted | InvitationNotUsable:
    """Use both secrets up, store the password and open the enrollment.

    One statement checks and uses them, so of two calls at once the second finds nothing (ADR-0069).
    """
    usable = _usable_invitation(secrets, now)
    if usable is None:
        return InvitationNotUsable()
    operator_id = await session.scalar(
        update(OperatorInvitation)
        .where(*usable)
        .values(accepted_at=now, token_hash=enrollment_token_hash)
        .returning(OperatorInvitation.operator_id)
    )
    if operator_id is None:
        return InvitationNotUsable()
    await session.execute(
        insert(OperatorCredential).values(
            operator_id=operator_id, password_hash=password_hash, updated_at=now
        )
    )
    await _record(session, ACCESS_OPERATOR_INVITATION_ACCEPTED, operator_id, now)
    return InvitationAccepted()


async def replace_authenticator(
    session: AsyncSession,
    enrollment_token: str | None,
    secret: bytes,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> AuthenticatorReplaced | NoEnrollment:
    """Store a new authenticator, not confirmed, in the place of the one before."""
    operator = await _enrolling_operator(session, enrollment_token, now)
    if operator is None:
        return NoEnrollment()
    await session.execute(delete(OperatorFactor).where(OperatorFactor.operator_id == operator.id))
    factor_id = new_identifier()
    encrypted = encrypt_totp_secret(key, factor_id, secret)
    session.add(
        OperatorFactor(
            id=factor_id,
            operator_id=operator.id,
            type="totp",
            encrypted_secret=encrypted.encrypted_secret,
            key_id=encrypted.key_id,
            created_at=now,
        )
    )
    return AuthenticatorReplaced(operator.email)


async def confirm_authenticator(  # noqa: PLR0913 - what the last step needs, each on its own
    session: AsyncSession,
    enrollment_token: str | None,
    code: str,
    key: TotpEncryptionKey,
    recovery_code_hashes: Sequence[bytes],
    now: dt.datetime,
) -> OperatorEnrolled | NoEnrollment | IncorrectCode:
    """Check a first code of the authenticator, store the recovery codes and activate."""
    operator = await _enrolling_operator(session, enrollment_token, now)
    if operator is None:
        return NoEnrollment()
    factor = await session.scalar(
        select(OperatorFactor).where(
            OperatorFactor.operator_id == operator.id, OperatorFactor.type == "totp"
        )
    )
    if factor is None:
        return IncorrectCode()
    # `ck_operator_factors_data_follows_type` holds both.
    assert factor.encrypted_secret is not None  # noqa: S101
    assert factor.key_id is not None  # noqa: S101
    encrypted = EncryptedTotpSecret(factor.key_id, factor.encrypted_secret)
    check = check_totp_code(decrypt_totp_secret([key], factor.id, encrypted), code, now, None)
    if isinstance(check, TotpCodeRefused):
        return IncorrectCode()
    await session.execute(
        update(OperatorFactor)
        .where(OperatorFactor.id == factor.id)
        .values(last_accepted_step=check.step)
    )
    session.add(
        OperatorFactor(
            id=new_identifier(),
            operator_id=operator.id,
            type="recovery_codes",
            recovery_code_hashes=list(recovery_code_hashes),
            created_at=now,
        )
    )
    await session.execute(
        update(Operator)
        .where(Operator.id == operator.id)
        .values(status=OperatorStatus.ACTIVE, version=Operator.version + 1, updated_at=now)
    )
    await _record(session, ACCESS_OPERATOR_ENROLLED, operator.id, now)
    return OperatorEnrolled()


def _usable_invitation(
    secrets: InvitationSecrets, now: dt.datetime
) -> tuple[ColumnElement[bool], ...] | None:
    """The conditions of the one invitation both secrets open, or `None` when one is malformed."""
    token_hash = hash_token(secrets.token)
    code_hash = hash_enrollment_code(secrets.enrollment_code)
    if token_hash is None or code_hash is None:
        return None
    invited = select(Operator.id).where(Operator.status == OperatorStatus.INVITED)
    return (
        OperatorInvitation.token_hash == token_hash,
        OperatorInvitation.enrollment_code_hash == code_hash,
        OperatorInvitation.accepted_at.is_(None),
        OperatorInvitation.revoked_at.is_(None),
        OperatorInvitation.expires_at > now,
        OperatorInvitation.operator_id.in_(invited),
    )


async def _enrolling_operator(
    session: AsyncSession, enrollment_token: str | None, now: dt.datetime
) -> Operator | None:
    """The operator whose open enrollment has this token, their row locked until the end.

    The lock makes two steps of one enrollment wait for each other: the second reads what the
    first left, and finds no invited operator once they are active.
    """
    token_hash = None if enrollment_token is None else hash_token(enrollment_token)
    if token_hash is None:
        return None
    operator: Operator | None = await session.scalar(
        select(Operator)
        .join(OperatorInvitation, OperatorInvitation.operator_id == Operator.id)
        .where(
            OperatorInvitation.token_hash == token_hash,
            OperatorInvitation.accepted_at > now - ENROLLMENT_LIFETIME,
            Operator.status == OperatorStatus.INVITED,
        )
        .with_for_update(of=Operator)
    )
    return operator


async def _record(
    session: AsyncSession, action: AuditAction, operator_id: uuid.UUID, now: dt.datetime
) -> None:
    """The operator acts on their own access: they are the actor and the target."""
    target = Target("operator", operator_id)
    await record_event(session, action, operator_actor(operator_id), None, target, NoDetails(), now)
