"""An invited operator enrolls: the invitation, the authenticator, the recovery codes (ADR-0116).

Every function works on the caller's session and never commits. The two secrets of an invitation are
used up together by its acceptance, which puts the hash of a new token, the enrollment's, in the
place of the link's: the row then stands for the enrollment, which ends when the authenticator is
confirmed or `ENROLLMENT_LIFETIME` after the acceptance (BKO-D44).
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field

from foundation_auth.second_factor import TotpEncryptionKey
from sqlalchemy.ext.asyncio import AsyncSession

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
    raise NotImplementedError


async def accept_invitation(
    session: AsyncSession,
    secrets: InvitationSecrets,
    password_hash: str,
    enrollment_token_hash: bytes,
    now: dt.datetime,
) -> InvitationAccepted | InvitationNotUsable:
    """Use both secrets up, store the password and open the enrollment."""
    raise NotImplementedError


async def replace_authenticator(
    session: AsyncSession,
    enrollment_token: str | None,
    secret: bytes,
    key: TotpEncryptionKey,
    now: dt.datetime,
) -> AuthenticatorReplaced | NoEnrollment:
    """Store a new authenticator, not confirmed, in the place of the one before."""
    raise NotImplementedError


async def confirm_authenticator(  # noqa: PLR0913 - what the last step needs, each on its own
    session: AsyncSession,
    enrollment_token: str | None,
    code: str,
    key: TotpEncryptionKey,
    recovery_code_hashes: Sequence[bytes],
    now: dt.datetime,
) -> OperatorEnrolled | NoEnrollment | IncorrectCode:
    """Check a first code of the authenticator, store the recovery codes and activate."""
    raise NotImplementedError
