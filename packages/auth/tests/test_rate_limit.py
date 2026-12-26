"""The rate limiter's decisions (ADR-0085): keys, fingerprints, networks, the answer for a count.

The statement itself, which needs a database, is tested with the backend's real-database tests.
"""

import pytest
from foundation_auth.rate_limit import (
    UNKNOWN_CLIENT,
    Allowed,
    Consumption,
    EmailChangePolicy,
    Limited,
    Operation,
    Policy,
    Quota,
    Scope,
    client_network,
    decide,
    email_change_quotas,
    fingerprint,
    most_restrictive,
    quotas_for,
)

SECRET = b"a secret shared by every copy"
SIGN_IN = Policy(window_seconds=900, address_max=30, identifier_max=10, pair_max=5)
RESET = Policy(window_seconds=3600, address_max=10, identifier_max=3)
EMAIL_CHANGE = EmailChangePolicy(window_seconds=3600, account_max=5, email_max=3)


@pytest.mark.req("CASE-AUTH-017")
def test_an_ipv6_client_is_counted_by_its_64_prefix() -> None:
    assert client_network("2001:db8:1:2:aaaa:bbbb:cccc:dddd") == "2001:db8:1:2::/64"
    assert client_network("2001:db8:1:2:1::1") == client_network("2001:db8:1:2:ffff::2")
    assert client_network("2001:db8:1:3::1") != client_network("2001:db8:1:2::1")


@pytest.mark.req("CASE-AUTH-017")
def test_an_ipv4_client_is_counted_by_its_address_and_a_mapped_one_alike() -> None:
    assert client_network("203.0.113.7") == "203.0.113.7"
    assert client_network("::ffff:203.0.113.7") == "203.0.113.7"


@pytest.mark.req("CASE-AUTH-017")
@pytest.mark.parametrize("address", [None, "", "not an address", "999.1.1.1"])
def test_a_client_with_no_usable_address_is_one_source(address: str | None) -> None:
    assert client_network(address) == UNKNOWN_CLIENT


@pytest.mark.req("CASE-AUTH-017")
def test_a_fingerprint_hides_the_value_and_depends_on_the_secret() -> None:
    key = fingerprint(SECRET, Operation.SIGN_IN, Scope.IDENTIFIER, "ada@example.org")

    assert "ada" not in key
    assert key.startswith("sign_in:identifier:")
    assert key != fingerprint(
        b"another secret", Operation.SIGN_IN, Scope.IDENTIFIER, "ada@example.org"
    )


@pytest.mark.req("CASE-AUTH-017")
def test_every_key_carries_its_operation_so_one_quota_never_spends_another() -> None:
    sign_in = fingerprint(SECRET, Operation.SIGN_IN, Scope.IDENTIFIER, "ada@example.org")
    reset = fingerprint(SECRET, Operation.PASSWORD_RESET, Scope.IDENTIFIER, "ada@example.org")

    assert sign_in != reset


@pytest.mark.req("CASE-AUTH-017")
def test_the_parts_of_a_pair_never_run_together() -> None:
    first = fingerprint(SECRET, Operation.SIGN_IN, Scope.PAIR, "ab", "c")
    second = fingerprint(SECRET, Operation.SIGN_IN, Scope.PAIR, "a", "bc")

    assert first != second


@pytest.mark.req("CASE-AUTH-017")
def test_sign_in_counts_the_address_first_then_the_email_and_the_pair_in_key_order() -> None:
    quotas = quotas_for(Operation.SIGN_IN, SIGN_IN, SECRET, "203.0.113.7", "ada@example.org")

    assert [quota.scope for quota in quotas][0] is Scope.ADDRESS
    assert {quota.scope for quota in quotas} == {Scope.ADDRESS, Scope.IDENTIFIER, Scope.PAIR}
    others = [quota.key for quota in quotas[1:]]
    assert others == sorted(others)
    limits = {quota.scope: quota.max_attempts for quota in quotas}
    assert limits == {Scope.ADDRESS: 30, Scope.IDENTIFIER: 10, Scope.PAIR: 5}
    assert {quota.window_seconds for quota in quotas} == {900}


@pytest.mark.req("CASE-AUTH-017")
def test_an_operation_with_no_pair_counts_the_address_and_the_email_only() -> None:
    quotas = quotas_for(Operation.PASSWORD_RESET, RESET, SECRET, "203.0.113.7", "ada@example.org")

    assert [quota.scope for quota in quotas] == [Scope.ADDRESS, Scope.IDENTIFIER]


@pytest.mark.req("CASE-AUTH-017")
def test_a_request_with_no_usable_email_counts_the_address_alone() -> None:
    quotas = quotas_for(Operation.SIGN_IN, SIGN_IN, SECRET, "203.0.113.7", None)

    assert [quota.scope for quota in quotas] == [Scope.ADDRESS]


@pytest.mark.req("CASE-AUTH-017")
def test_the_keys_of_the_same_email_from_two_addresses_share_the_email_and_not_the_pair() -> None:
    first = quotas_for(Operation.SIGN_IN, SIGN_IN, SECRET, "203.0.113.7", "ada@example.org")
    second = quotas_for(Operation.SIGN_IN, SIGN_IN, SECRET, "198.51.100.9", "ada@example.org")

    keys = {
        scope: (a.key, b.key) for a, b in zip(first, second, strict=True) for scope in [a.scope]
    }
    assert keys[Scope.IDENTIFIER][0] == keys[Scope.IDENTIFIER][1]
    assert keys[Scope.PAIR][0] != keys[Scope.PAIR][1]
    assert keys[Scope.ADDRESS][0] != keys[Scope.ADDRESS][1]


@pytest.mark.req("CASE-AUTH-051")
def test_an_email_change_counts_the_account_first_then_the_new_address() -> None:
    quotas = email_change_quotas(EMAIL_CHANGE, SECRET, "account-1", "ada@example.org")

    assert [(quota.scope, quota.max_attempts, quota.window_seconds) for quota in quotas] == [
        (Scope.ACCOUNT, 5, 3600),
        (Scope.IDENTIFIER, 3, 3600),
    ]
    assert [quota.key.rsplit(":", 1)[0] for quota in quotas] == [
        "email_change:account",
        "email_change:identifier",
    ]
    assert not any("ada" in quota.key or "account-1" in quota.key for quota in quotas)


@pytest.mark.req("CASE-AUTH-051")
def test_two_accounts_asking_for_one_new_address_share_its_count_only() -> None:
    first = email_change_quotas(EMAIL_CHANGE, SECRET, "account-1", "ada@example.org")
    second = email_change_quotas(EMAIL_CHANGE, SECRET, "account-2", "ada@example.org")

    assert first[0].key != second[0].key
    assert first[1].key == second[1].key


@pytest.mark.req("CASE-AUTH-017")
def test_the_limit_itself_is_allowed_and_the_next_attempt_is_not() -> None:
    quota = Quota("k", Scope.PAIR, max_attempts=5, window_seconds=900)

    assert decide(quota, Consumption(count=5, retry_after_seconds=60)) == Allowed()
    assert decide(quota, Consumption(count=6, retry_after_seconds=60)) == Limited(Scope.PAIR, 60)


@pytest.mark.req("CASE-AUTH-017")
def test_of_several_limits_the_delay_is_the_one_that_lifts_last() -> None:
    chosen = most_restrictive([Limited(Scope.PAIR, 30), Limited(Scope.IDENTIFIER, 500)])

    assert chosen == Limited(Scope.IDENTIFIER, 500)
