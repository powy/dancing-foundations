"""Session and single-use tokens: made, encoded and hashed as `contract/stored-formats.md` says.

A token is 32 bytes from the system's secure random generator, sent to the client as base64url
without padding (43 characters). Only the SHA-256 of the 32 bytes is stored, so a copy of the
database cannot be used to sign in. A re-authentication code is shorter, since a person types it:
the same document says how it is hashed and what protects it. The functions are pure apart from the
random generator.
"""

import base64
import binascii
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from typing import Final

TOKEN_BYTES: Final = 32
TOKEN_LENGTH: Final = 43
HASH_BYTES: Final = 32
# A code a person types, sent by email (ADR-0070).
CODE_DIGITS: Final = 8


@dataclass(frozen=True)
class IssuedToken:
    """A new token: `value` goes to the client once, `token_hash` is what is stored."""

    value: str
    token_hash: bytes

    def __repr__(self) -> str:
        # A token never reaches a log, even by a careless `print` or a failed assertion.
        return "IssuedToken(value=<redacted>, token_hash=<redacted>)"


def encode_token(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_token(value: str) -> bytes | None:
    """The 32 bytes a token stands for, or `None` for anything else.

    Only the canonical form is accepted (43 characters of the URL-safe alphabet), so a token has
    one spelling and a malformed value never reaches the database.
    """
    if len(value) != TOKEN_LENGTH or not value.isascii():
        return None
    try:
        raw = base64.b64decode(value + "=", altchars=b"-_", validate=True)
    except binascii.Error:
        return None
    return raw if len(raw) == TOKEN_BYTES and encode_token(raw) == value else None


def hash_raw_token(raw: bytes) -> bytes:
    return hashlib.sha256(raw).digest()


def hash_token(value: str) -> bytes | None:
    """The stored hash of a token a client sent, or `None` when it is not a token."""
    raw = decode_token(value)
    return None if raw is None else hash_raw_token(raw)


def issue_token() -> IssuedToken:
    raw = secrets.token_bytes(TOKEN_BYTES)
    return IssuedToken(value=encode_token(raw), token_hash=hash_raw_token(raw))


def encode_code(number: int) -> str:
    """The code of a number below `10 ** CODE_DIGITS`, its leading zeros kept."""
    return f"{number:0{CODE_DIGITS}d}"


def issue_code() -> str:
    """A new code: digits a person types, unlike a token."""
    return encode_code(secrets.randbelow(10**CODE_DIGITS))


def hash_code(session_id: uuid.UUID, row_id: uuid.UUID, code: str) -> bytes:
    """The stored hash of a code: the session that asked, the code's own row, then its digits."""
    return hashlib.sha256(session_id.bytes + row_id.bytes + code.encode("ascii")).digest()
