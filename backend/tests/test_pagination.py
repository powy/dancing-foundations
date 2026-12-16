"""The cursor: round trip, binding to its context, and refusal of anything unreadable (ADR-0060)."""

import base64
import datetime as dt
import uuid

import pytest

from app.core.identifiers import new_identifier
from app.core.pagination import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    Position,
    clamp_page_size,
    context_hash,
    decode_cursor,
    encode_cursor,
)

pytestmark = pytest.mark.req("CASE-ORG-037")

POSITION = Position(dt.datetime(2026, 12, 1, 8, 30, 0, 123456, tzinfo=dt.UTC), new_identifier())


def test_a_cursor_gives_back_its_position() -> None:
    context = context_hash("list", "org")

    assert decode_cursor(encode_cursor(POSITION, context), context) == POSITION


def test_a_cursor_made_in_another_context_is_refused() -> None:
    token = encode_cursor(POSITION, context_hash("list", "org-a"))

    assert decode_cursor(token, context_hash("list", "org-b")) is None


def test_the_parts_of_a_context_cannot_be_shifted() -> None:
    assert context_hash("a", "bc") != context_hash("ab", "c")
    assert context_hash("a\x1fb", "c") != context_hash("a", "b\x1fc")
    assert context_hash("1:a", "") != context_hash("", "1:a")


def _token(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "token",
    [
        "",
        "not a cursor",
        _token("{"),
        _token('{"context": "c", "at": "2026-12-01T00:00:00+00:00"}'),
        _token('{"context": "c", "at": "yesterday", "id": "' + str(uuid.uuid4()) + '"}'),  # noqa: TID251
        _token('{"context": "c", "at": "2026-12-01T00:00:00", "id": "' + str(uuid.uuid4()) + '"}'),  # noqa: TID251
        _token('{"context": "c", "at": "2026-12-01T00:00:00+00:00", "id": "x"}'),
        _token('{"context": "c", "at": "2026-12-01T00:00:00+00:00", "id": "1", "more": 1}'),
        _token('{"context": 1, "at": 1, "id": 1}'),
    ],
)
def test_an_unreadable_cursor_is_refused(token: str) -> None:
    assert decode_cursor(token, "c") is None


@pytest.mark.parametrize(
    ("requested", "expected"),
    [(None, DEFAULT_PAGE_SIZE), (10, 10), (10_000, MAX_PAGE_SIZE), (0, 1), (-5, 1)],
)
def test_the_page_size_is_bounded(requested: int | None, expected: int) -> None:
    assert clamp_page_size(requested) == expected
