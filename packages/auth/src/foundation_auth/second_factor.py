"""The second factor: authenticator codes (TOTP) and recovery codes (ADR-0116).

The module knows no table and never commits. A code works once only if the application stores what
is returned (`step`, `remaining_hashes`) in the transaction that read what was given, with the row
locked from the read to the write: otherwise two requests could use one code. The stored forms are in
`contract/stored-formats.md`. The functions are pure apart from the random generator, which makes
the secrets, the recovery codes and the nonce of an encryption.
"""

import base64
import binascii
import datetime as dt
import hashlib
import hmac
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pyotp import HOTP, TOTP

TOTP_SECRET_BYTES: Final = 20
TOTP_CODE_DIGITS: Final = 6
TOTP_STEP_SECONDS: Final = 30
# One step of clock drift is tolerated each way (ADR-0116, rule 12).
TOTP_DRIFT_STEPS: Final = 1
TOTP_ENCRYPTION_KEY_BYTES: Final = 32
TOTP_ENCRYPTION_KEY_ID_BYTES: Final = 8
NONCE_BYTES: Final = 12
TAG_BYTES: Final = 16
ENCRYPTED_TOTP_SECRET_BYTES: Final = NONCE_BYTES + TOTP_SECRET_BYTES + TAG_BYTES
UNIX_EPOCH: Final = dt.datetime(1970, 1, 1, tzinfo=dt.UTC)

RECOVERY_CODE_COUNT: Final = 10
RECOVERY_CODE_BYTES: Final = 15
RECOVERY_CODE_LENGTH: Final = 24
RECOVERY_CODE_GROUP_LENGTH: Final = 4


@dataclass(frozen=True)
class TotpEncryptionKey:
    """A key that encrypts authenticator secrets. `key_id` is stored beside what it encrypted."""

    value: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if len(self.value) != TOTP_ENCRYPTION_KEY_BYTES:
            message = f"a key of the authenticator secrets is {TOTP_ENCRYPTION_KEY_BYTES} bytes"
            raise ValueError(message)

    @property
    def key_id(self) -> str:
        return hashlib.sha256(self.value).digest()[:TOTP_ENCRYPTION_KEY_ID_BYTES].hex()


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
class IssuedEnrollmentCode:
    """A new enrollment code: `value` is shown once to who invites, `code_hash` is what is stored."""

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
    return secrets.token_bytes(TOTP_SECRET_BYTES)


def read_totp_secret(value: str) -> bytes | None:
    """The secret written in base32, as an authenticator application takes it, or `None`."""
    try:
        secret = base64.b32decode(value)
    except ValueError:
        return None
    # Base32 padding would pass for characters of the secret.
    return secret if len(secret) == TOTP_SECRET_BYTES else None


def written_totp_secret(secret: bytes) -> str:
    """The secret in base32, for a person who types it in an authenticator application."""
    return base64.b32encode(secret).decode("ascii")


def totp_uri(secret: bytes, issuer: str, account: str) -> str:
    """The `otpauth://` address of a secret, which a page shows as a QR code.

    An authenticator application lists the code under `issuer` and `account`. The address holds
    the secret: never log or store it.
    """
    generator = TOTP(
        written_totp_secret(secret), digits=TOTP_CODE_DIGITS, interval=TOTP_STEP_SECONDS
    )
    return generator.provisioning_uri(name=account, issuer_name=issuer)


def current_totp_code(secret: bytes, now: dt.datetime) -> str:
    """The code an authenticator application shows at `now`."""
    return _code_generator(secret).at(_step_at(now))


def check_totp_code(
    secret: bytes, code: str, now: dt.datetime, last_accepted_step: int | None
) -> TotpCodeCheck:
    """Check a code at `now`, one step of clock drift tolerated each way.

    Only a step after `last_accepted_step` (`None` before the first code) is accepted.
    """
    if len(code) != TOTP_CODE_DIGITS or not (code.isascii() and code.isdigit()):
        return TotpCodeRefused()
    current_step = _step_at(now)
    first_step = max(current_step - TOTP_DRIFT_STEPS, 0)
    if last_accepted_step is not None:
        first_step = max(first_step, last_accepted_step + 1)
    generator = _code_generator(secret)
    # The latest step first: two steps can share a code, and storing the earlier one would leave
    # the code usable again.
    for step in range(current_step + TOTP_DRIFT_STEPS, first_step - 1, -1):
        if hmac.compare_digest(generator.at(step), code):
            return TotpCodeAccepted(step)
    return TotpCodeRefused()


def encrypt_totp_secret(
    key: TotpEncryptionKey, factor_id: uuid.UUID, secret: bytes
) -> EncryptedTotpSecret:
    """Encrypt a secret for the factor `factor_id`: another factor's row cannot use the result."""
    if len(secret) != TOTP_SECRET_BYTES:
        message = f"an authenticator secret is {TOTP_SECRET_BYTES} bytes"
        raise ValueError(message)
    # Made here and not an argument: a nonce used twice with one key would break the encryption.
    nonce = secrets.token_bytes(NONCE_BYTES)
    ciphertext = AESGCM(key.value).encrypt(nonce, secret, _associated_data(factor_id))
    return EncryptedTotpSecret(key.key_id, nonce + ciphertext)


def decrypt_totp_secret(
    keys: Sequence[TotpEncryptionKey], factor_id: uuid.UUID, encrypted: EncryptedTotpSecret
) -> bytes:
    """The secret, read with the key it names among `keys` (several while a key is rotated).

    Raises `TotpSecretUnreadableError` when no key has that identifier, or when the value was
    changed, moved to another factor or has the wrong length: a fault, never a wrong code.
    """
    key = next((key for key in keys if key.key_id == encrypted.key_id), None)
    if key is None:
        message = f"no key has the identifier {encrypted.key_id}"
        raise TotpSecretUnreadableError(message)
    if len(encrypted.encrypted_secret) != ENCRYPTED_TOTP_SECRET_BYTES:
        message = f"the authenticator secret of the factor {factor_id} has the wrong length"
        raise TotpSecretUnreadableError(message)
    nonce = encrypted.encrypted_secret[:NONCE_BYTES]
    ciphertext = encrypted.encrypted_secret[NONCE_BYTES:]
    try:
        return AESGCM(key.value).decrypt(nonce, ciphertext, _associated_data(factor_id))
    except InvalidTag as error:
        message = f"the authenticator secret of the factor {factor_id} was changed or moved"
        raise TotpSecretUnreadableError(message) from error


def issue_recovery_codes() -> tuple[IssuedRecoveryCode, ...]:
    """Ten new recovery codes, which replace the ones an operator had."""
    return tuple(_issue_recovery_code() for _ in range(RECOVERY_CODE_COUNT))


def hash_recovery_code(value: str) -> bytes | None:
    """The stored hash of a code a person typed, or `None` when it is not a recovery code."""
    compact = value.replace(" ", "").replace("-", "")
    if len(compact) != RECOVERY_CODE_LENGTH or not compact.isascii():
        return None
    try:
        raw = base64.b32decode(compact, casefold=True)
    except binascii.Error:
        return None
    # Base32 padding would pass for characters of the code.
    return hashlib.sha256(raw).digest() if len(raw) == RECOVERY_CODE_BYTES else None


def use_recovery_code(unused_hashes: Sequence[bytes], value: str) -> RecoveryCodeUse:
    """Use a code once: it is accepted when its hash is among the unused ones, and taken out."""
    code_hash = hash_recovery_code(value)
    if code_hash is None or code_hash not in unused_hashes:
        return RecoveryCodeRefused()
    return RecoveryCodeAccepted(tuple(unused for unused in unused_hashes if unused != code_hash))


def issue_enrollment_code() -> IssuedEnrollmentCode:
    """A new enrollment code, which an operator's invitation asks for beside its emailed link."""
    # The form of a recovery code: one format, read and hashed one way.
    code = _issue_recovery_code()
    return IssuedEnrollmentCode(code.value, code.code_hash)


def hash_enrollment_code(value: str) -> bytes | None:
    """The stored hash of a code a person typed, or `None` when it is not an enrollment code."""
    return hash_recovery_code(value)


def _step_at(now: dt.datetime) -> int:
    return (now - UNIX_EPOCH) // dt.timedelta(seconds=TOTP_STEP_SECONDS)


def _code_generator(secret: bytes) -> HOTP:
    return HOTP(written_totp_secret(secret), digits=TOTP_CODE_DIGITS)


def _associated_data(factor_id: uuid.UUID) -> bytes:
    return f"totp-secret:{factor_id}".encode("ascii")


def _issue_recovery_code() -> IssuedRecoveryCode:
    raw = secrets.token_bytes(RECOVERY_CODE_BYTES)
    encoded = base64.b32encode(raw).decode("ascii")
    groups = (
        encoded[start : start + RECOVERY_CODE_GROUP_LENGTH]
        for start in range(0, RECOVERY_CODE_LENGTH, RECOVERY_CODE_GROUP_LENGTH)
    )
    return IssuedRecoveryCode("-".join(groups), hashlib.sha256(raw).digest())
