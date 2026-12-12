"""Removal of secrets from what the application records (ADR-0050).

Pure functions over plain values. A filter on key names cannot see every secret, so this is
one layer: tokens travel in the URL fragment, spans hold route templates, and exception
messages are never logged (ADR-0050, ADR-0083). What the layer catches is the key of a
logged field, a key of a nested mapping, a password in a URL and a `name=value` pair of a
sensitive name inside a message.
"""

import re
from collections.abc import Mapping

REDACTED = "[redacted]"

# A key is sensitive when its lower-cased name, with `-` read as `_`, contains one of these.
# Over-redacting (`token_count`) costs a log field; under-redacting leaks a secret.
SENSITIVE_KEY_PARTS: tuple[str, ...] = (
    "password",
    "passwd",
    "passphrase",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "credential",
    "private_key",
    "signature",
    "signed_url",
    "session_id",
    "sessionid",
    "csrf",
    "database_url",
    "dsn",
)

_CREDENTIALS_IN_URL = re.compile(r"(://[^/\s:@]*:)[^@\s/]+(@)")
_SECRET_PAIR = re.compile(
    r"(?i)\b([\w-]*(?:password|passwd|secret|token|api[_-]?key|authorization)[\w-]*)"
    r"(\s*[=:]\s*)(?:bearer\s+)?[^\s&,;\"']+"
)
_MAXIMUM_DEPTH = 8


def is_sensitive_key(key: str) -> bool:
    normalized = key.lower().replace("-", "_")
    return any(part in normalized for part in SENSITIVE_KEY_PARTS)


def redact_text(text: str) -> str:
    """Return `text` without the password of a URL and without the value of a `secret=…` pair."""
    without_url_password = _CREDENTIALS_IN_URL.sub(rf"\1{REDACTED}\2", text)
    return _SECRET_PAIR.sub(rf"\1\2{REDACTED}", without_url_password)


def redact(value: object, _depth: int = 0) -> object:
    """Return a copy of `value` with the value of every sensitive key replaced.

    Mappings and sequences are copied, never changed. Anything nested deeper than a few
    levels is replaced too: a value that deep is not one a log line should carry.
    """
    if _depth > _MAXIMUM_DEPTH:
        return REDACTED
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if is_sensitive_key(str(key)) else redact(item, _depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact(item, _depth + 1) for item in value]
    return value
