"""The request identifier: accepted in a strict format, otherwise generated (ADR-0050, C10).

The identifier sent by the frontend is untrusted text that ends up in every log line, so it is
kept only when it is 8 to 64 characters of letters, digits, `-` and `_`. Anything else,
including a value with a line break or a quote, is replaced by a new identifier.
"""

import re
from contextvars import ContextVar

from app.core.identifiers import new_identifier

REQUEST_ID_HEADER = "x-request-id"

_VALID = re.compile(r"[A-Za-z0-9_-]{8,64}")

# The identifier of the request being handled; async tasks inherit it through `await`.
current_request_id: ContextVar[str | None] = ContextVar("current_request_id", default=None)


def choose_request_id(received: str | None, generated: str) -> str:
    """Return the received identifier when its format is valid, otherwise `generated`."""
    if received is not None and _VALID.fullmatch(received):
        return received
    return generated


def generate_request_id() -> str:
    return str(new_identifier())
