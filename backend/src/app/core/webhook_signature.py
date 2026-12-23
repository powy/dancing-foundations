"""The signature of an incoming webhook, in the Standard Webhooks scheme (ADR-0066 rule 2).

Resend signs through Svix, which follows Standard Webhooks with `svix-` header names: three
headers (an identifier, a timestamp in seconds, and one or more `v1,<base64>` signatures), the
HMAC-SHA256 of `<id>.<timestamp>.<raw body>` under a secret written `whsec_<base64>`. The scheme
is small and written out in full by its specification, so it is implemented here with the
standard library instead of adding the provider's library as a dependency; a known-answer test
of the specification's own vector keeps it honest (ADR-0066 rule 2 prefers the provider's library:
this departure is a decision to confirm).

Every function is pure: the clock and the secrets are arguments. The check runs on the raw bytes
of the body, before anything decodes it, compares in constant time, refuses a timestamp outside
the tolerance in either direction, and accepts any of several secrets, so a secret can be rotated
without an outage.
"""

import base64
import binascii
import datetime as dt
import hashlib
import hmac
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

SECRET_PREFIX = "whsec_"  # noqa: S105 - the format's marker, not a secret
SIGNATURE_VERSION = "v1"
# The header names of the two spellings: Standard Webhooks and Svix, which Resend uses.
HEADER_PREFIXES = ("webhook-", "svix-")
# A request older or newer than this is refused: it blocks the replay of an intercepted one.
TOLERANCE = dt.timedelta(minutes=5)
MAX_IDENTIFIER_LENGTH = 256
# A sender offers one signature per secret it signs with: a few. More is an attack on the check.
MAX_OFFERED_SIGNATURES = 10
MAX_SIGNATURES_HEADER_LENGTH = 2048


@dataclass(frozen=True)
class VerifiedDelivery:
    """The signature is valid: the sender's identifier of this delivery and its timestamp."""

    delivery_id: str
    sent_at: dt.datetime


@dataclass(frozen=True)
class SignatureRefused:
    """The request is not proven to come from the provider; the reason is for no response."""


def decode_webhook_secret(value: str) -> bytes:
    """The key inside `whsec_<base64>`; raise `ValueError` for any other shape."""
    if not value.startswith(SECRET_PREFIX):
        raise ValueError("a webhook secret starts with whsec_")
    try:
        key = base64.b64decode(value.removeprefix(SECRET_PREFIX), validate=True)
    except binascii.Error:
        raise ValueError("a webhook secret is base64 after whsec_") from None
    if not key:
        raise ValueError("a webhook secret is not empty")
    return key


def sign(key: bytes, delivery_id: str, timestamp: str, body: bytes) -> str:
    """The `v1,<base64>` signature of a delivery: what a sender writes, and a test fixture too."""
    signed = f"{delivery_id}.{timestamp}.".encode() + body
    digest = hmac.new(key, signed, hashlib.sha256).digest()
    return f"{SIGNATURE_VERSION},{base64.b64encode(digest).decode('ascii')}"


def _header(headers: Mapping[str, str], name: str) -> str | None:
    for prefix in HEADER_PREFIXES:
        value = headers.get(prefix + name)
        if value is not None:
            return value
    return None


def verify(
    keys: Sequence[bytes], headers: Mapping[str, str], body: bytes, now: dt.datetime
) -> VerifiedDelivery | SignatureRefused:
    """Check the delivery against every key; `headers` are written in lower case."""
    delivery_id = _header(headers, "id")
    timestamp = _header(headers, "timestamp")
    signatures = _header(headers, "signature")
    if delivery_id is None or timestamp is None or signatures is None:
        return SignatureRefused()
    if not delivery_id or len(delivery_id) > MAX_IDENTIFIER_LENGTH:
        return SignatureRefused()
    sent_at = _instant(timestamp)
    if sent_at is None or abs(now - sent_at) > TOLERANCE:
        return SignatureRefused()
    # The header is read by anyone who can reach the route, so its size is bounded before any
    # work is done for it.
    if len(signatures) > MAX_SIGNATURES_HEADER_LENGTH:
        return SignatureRefused()
    offered = [
        part.encode("ascii", "replace")
        for part in signatures.split()[:MAX_OFFERED_SIGNATURES]
        if part.startswith(f"{SIGNATURE_VERSION},")
    ]
    # The body is hashed once per key, never once per offered signature. Every key and every
    # offered signature is compared, with no early exit on a match: the time taken does not say
    # which secret, or how much of one, was right.
    expected = [sign(key, delivery_id, timestamp, body).encode("ascii") for key in keys]
    matches = [
        hmac.compare_digest(wanted, candidate) for wanted in expected for candidate in offered
    ]
    if not any(matches):
        return SignatureRefused()
    return VerifiedDelivery(delivery_id=delivery_id, sent_at=sent_at)


def _instant(timestamp: str) -> dt.datetime | None:
    if not (timestamp.isascii() and timestamp.isdigit()) or len(timestamp) > 11:
        return None
    return dt.datetime.fromtimestamp(int(timestamp), dt.UTC)
