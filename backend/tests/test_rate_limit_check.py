"""The limiter's order and its failure, with an in-memory store (ADR-0085, rules 3, 7 and 9).

The statement itself is tested on a real database in `tests/database/test_rate_limit.py`.
"""

import asyncio

import pytest
from foundation_auth.rate_limit import (
    Allowed,
    Consumption,
    Decision,
    Limited,
    Operation,
    Policy,
    Quota,
    RateLimiterUnavailableError,
    Scope,
    check_rate_limits,
    quotas_for,
)
from sqlalchemy.exc import OperationalError

SECRET = b"a secret shared by every copy"
SIGN_IN = Policy(window_seconds=900, address_max=30, identifier_max=10, pair_max=5)


class FakeStore:
    """Counts in memory and can fail."""

    def __init__(self, *, failing: bool = False) -> None:
        self.counts: dict[str, int] = {}
        self.failing = failing

    async def consume(self, session: object, key: str, window_seconds: int) -> Consumption:
        if self.failing:
            raise OperationalError("SELECT 1", {}, Exception("the store is down"))
        self.counts[key] = self.counts.get(key, 0) + 1
        return Consumption(count=self.counts[key], retry_after_seconds=window_seconds)


def check(store: FakeStore, quotas: tuple[Quota, ...]) -> Decision:
    # The in-memory store reads no session.
    return asyncio.run(check_rate_limits(None, store, quotas))  # type: ignore[arg-type]


@pytest.mark.req("CASE-AUTH-017")
def test_an_attempt_over_the_address_limit_writes_no_other_row() -> None:
    policy = Policy(window_seconds=60, address_max=1, identifier_max=5, pair_max=5)
    store = FakeStore()
    quotas = quotas_for(Operation.SIGN_IN, policy, SECRET, "203.0.113.7", "ada@example.org")

    first = check(store, quotas)
    second = check(store, quotas)

    assert first == Allowed()
    assert isinstance(second, Limited)
    assert second.scope is Scope.ADDRESS
    # The second attempt counted the address key and no other: the others were counted once.
    assert store.counts[quotas[0].key] == 2
    assert all(store.counts[quota.key] == 1 for quota in quotas[1:])


@pytest.mark.req("CASE-AUTH-017")
def test_over_the_email_limit_the_attempt_is_limited_and_still_counted_on_every_key() -> None:
    policy = Policy(window_seconds=60, address_max=10, identifier_max=1, pair_max=10)
    store = FakeStore()
    quotas = quotas_for(Operation.SIGN_IN, policy, SECRET, "203.0.113.7", "ada@example.org")

    check(store, quotas)
    decision = check(store, quotas)

    assert decision == Limited(Scope.IDENTIFIER, 60)
    assert all(store.counts[quota.key] == 2 for quota in quotas)


@pytest.mark.req("CASE-AUTH-018")
def test_a_store_that_fails_is_an_unavailable_limiter_never_a_decision() -> None:
    quotas = quotas_for(Operation.SIGN_IN, SIGN_IN, SECRET, "203.0.113.7", "ada@example.org")

    with pytest.raises(RateLimiterUnavailableError):
        check(FakeStore(failing=True), quotas)
