"""The second factor: authenticator codes (TOTP) and recovery codes (ADR-0116).

The module knows no table and never commits: the application stores what these functions return,
in the transaction that read what they were given. The stored forms are in
`contract/stored-formats.md`. The functions are pure apart from the random generator, which makes
the secrets, the recovery codes and the nonce of an encryption.
"""

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class TotpKey:
    """A key that encrypts authenticator secrets. `key_id` is stored beside what it encrypted."""

    value: bytes = field(repr=False)

    @property
    def key_id(self) -> str:
        raise NotImplementedError


@dataclass(frozen=True)
class EncryptedTotpSecret:
    """An authenticator secret as it is stored, with the identifier of its key."""

    key_id: str
    encrypted_secret: bytes


class TotpSecretUnreadableError(Exception):
    """No key given reads the stored secret: a missing key or a changed row, never a wrong code."""


@dataclass(frozen=True)
class TotpCodeAccepted:
    """The code is right. `step` replaces the last accepted step, or the code works again."""

    step: int


@dataclass(frozen=True)
class TotpCodeRefused:
    """The code is malformed, wrong, outside its window or already used."""


TotpCodeCheck = TotpCodeAccepted | TotpCodeRefused


@dataclass(frozen=True)
class IssuedRecoveryCode:
    """A new recovery code: `value` is shown once, `code_hash` is what is stored."""

    value: str = field(repr=False)
    code_hash: bytes = field(repr=False)


@dataclass(frozen=True)
class RecoveryCodeAccepted:
    """The code is right. `remaining_hashes` replaces the stored hashes, or the code works again."""

    remaining_hashes: tuple[bytes, ...]


@dataclass(frozen=True)
class RecoveryCodeRefused:
    """The code is malformed, unknown or already used."""


RecoveryCodeUse = RecoveryCodeAccepted | RecoveryCodeRefused


def issue_totp_secret() -> bytes:
    """A new authenticator secret, to encrypt before it is stored."""
    raise NotImplementedError


def check_totp_code(
    secret: bytes, code: str, now: dt.datetime, last_accepted_step: int | None
) -> TotpCodeCheck:
    """Check a code at `now`, one step of clock drift tolerated each way.

    Only a step after `last_accepted_step` (`None` before the first code) is accepted.
    """
    raise NotImplementedError


def encrypt_totp_secret(key: TotpKey, factor_id: uuid.UUID, secret: bytes) -> EncryptedTotpSecret:
    """Encrypt a secret for the factor `factor_id`: another factor's row cannot use the result."""
    raise NotImplementedError


def decrypt_totp_secret(
    keys: Sequence[TotpKey], factor_id: uuid.UUID, encrypted: EncryptedTotpSecret
) -> bytes:
    """The secret, read with the key it names among `keys` (several while a key is rotated)."""
    raise NotImplementedError


def issue_recovery_codes() -> tuple[IssuedRecoveryCode, ...]:
    """Ten new recovery codes, which replace the ones an operator had."""
    raise NotImplementedError


def hash_recovery_code(value: str) -> bytes | None:
    """The stored hash of a code a person typed, or `None` when it is not a recovery code."""
    raise NotImplementedError


def use_recovery_code(unused_hashes: Sequence[bytes], value: str) -> RecoveryCodeUse:
    """Use a code once: it is accepted when its hash is among the unused ones, and taken out."""
    raise NotImplementedError
