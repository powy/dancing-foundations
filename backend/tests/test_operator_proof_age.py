"""How long an operator's proof of the second factor stays fresh (ADR-0116, rule 11)."""

import datetime as dt

import pytest

from app.platform.operators.fresh_proof import proof_is_fresh

NOW = dt.datetime(2026, 12, 25, 12, 0, tzinfo=dt.UTC)


@pytest.mark.req("BKO-R6")
@pytest.mark.parametrize(
    ("age", "fresh"),
    [
        (dt.timedelta(0), True),
        (dt.timedelta(minutes=5) - dt.timedelta(microseconds=1), True),
        (dt.timedelta(minutes=5), False),
        (dt.timedelta(hours=11), False),
        # An instant in the future is no proof.
        (-dt.timedelta(seconds=1), False),
    ],
)
def test_a_proof_is_fresh_for_less_than_five_minutes(age: dt.timedelta, *, fresh: bool) -> None:
    assert proof_is_fresh(NOW - age, NOW) is fresh
