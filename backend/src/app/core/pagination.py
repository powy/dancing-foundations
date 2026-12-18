"""Cursor pagination: the opaque token, its binding to a request and the page size (ADR-0060).

A cursor is base64url JSON holding the sort position of the last item of a page and a hash of the
context it was made in (the endpoint, the organization, the order and the filters). It is not
secret: a forged one can only point to a position in data the caller may already read, because the
query stays scoped. It is untrusted input all the same, parsed by a strict model, and one that is
unreadable or made in another context is refused like any invalid parameter (the caller answers
`422` with the field code `invalid`, located at `["query", "cursor"]`).

Every function here is pure.
"""

import base64
import binascii
import datetime as dt
import hashlib
import uuid
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


@dataclass(frozen=True)
class Position:
    """Where a page stopped: the sort value of its last item and its identifier, the tie-breaker."""

    at: dt.datetime
    id: uuid.UUID
    # The value of a text sort criterion (a title), for the orderings that have one.
    key: str | None = None


class _CursorBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    context: str
    at: str
    id: str
    key: str | None = None


def context_hash(*parts: str) -> str:
    """A short digest of what a cursor is bound to, in an unambiguous encoding of its parts."""
    joined = "".join(f"{len(part)}:{part}" for part in parts)
    return hashlib.sha256(joined.encode()).hexdigest()[:16]


def clamp_page_size(requested: int | None) -> int:
    """The default size when none is asked, never more than the maximum, never less than one."""
    if requested is None:
        return DEFAULT_PAGE_SIZE
    return max(1, min(requested, MAX_PAGE_SIZE))


def encode_cursor(position: Position, context: str) -> str:
    body = _CursorBody(
        context=context, at=position.at.isoformat(), id=str(position.id), key=position.key
    )
    return base64.urlsafe_b64encode(body.model_dump_json().encode()).decode().rstrip("=")


def decode_cursor(token: str, context: str) -> Position | None:
    """The position a cursor holds, or `None` when it is unreadable or made in another context."""
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        body = _CursorBody.model_validate_json(raw)
        at = dt.datetime.fromisoformat(body.at)
        position = Position(at, uuid.UUID(body.id), body.key)
    except binascii.Error, ValueError, ValidationError:
        return None
    if body.context != context or at.tzinfo is None:
        return None
    return position
