"""The decision of ADR-0070, point 1: when a proof of identity is recent enough."""

from datetime import UTC, datetime, timedelta

import pytest
from foundation_auth.sessions import is_recent

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
TEN_MINUTES = timedelta(minutes=10)


@pytest.mark.req("CASE-SESSION-007")
@pytest.mark.parametrize("age", [timedelta(0), timedelta(minutes=9, seconds=59)])
def test_a_proof_younger_than_the_age_is_recent(age: timedelta) -> None:
    assert is_recent(NOW, NOW - age, TEN_MINUTES)


@pytest.mark.req("CASE-SESSION-007")
@pytest.mark.parametrize("age", [TEN_MINUTES, timedelta(hours=1)])
def test_a_proof_as_old_as_the_age_or_older_is_not_recent(age: timedelta) -> None:
    assert not is_recent(NOW, NOW - age, TEN_MINUTES)


@pytest.mark.req("CASE-SESSION-007")
def test_a_missing_proof_and_one_in_the_future_are_not_recent() -> None:
    assert not is_recent(NOW, None, TEN_MINUTES)
    assert not is_recent(NOW, NOW + timedelta(seconds=1), TEN_MINUTES)
