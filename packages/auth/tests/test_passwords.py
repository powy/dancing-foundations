"""Password hashing (ADR-0019, CTR-R15): parameters, outcomes, the budget and the vectors."""

import asyncio
import json
from pathlib import Path

import pytest
from foundation_auth.passwords import (
    PHC_PREFIX,
    PasswordAccepted,
    PasswordHashParameters,
    PasswordRejected,
    check_password,
    concurrent_hashes_allowed,
    create_password_hashing,
    hash_password,
)

# Small and fast: the tests check behavior, not the cost of the defaults.
FAST = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
VECTORS = Path(__file__).parents[3] / "contract" / "auth-vectors.json"


def test_the_defaults_are_owasps_minimum_configuration() -> None:
    assert PasswordHashParameters() == PasswordHashParameters(19456, 2, 1)


def test_a_hash_is_an_argon2id_phc_string_carrying_the_parameters() -> None:
    stored = hash_password(FAST, "a password")

    assert stored.startswith(PHC_PREFIX)
    assert "$v=19$m=64,t=1,p=1$" in stored


def test_two_hashes_of_one_password_differ_by_their_salt() -> None:
    assert hash_password(FAST, "a password") != hash_password(FAST, "a password")


def test_the_right_password_is_accepted_without_a_new_hash() -> None:
    stored = hash_password(FAST, "a password")

    assert check_password(FAST, "a password", stored) == PasswordAccepted(new_hash=None)


def test_a_wrong_password_is_rejected() -> None:
    stored = hash_password(FAST, "a password")

    assert check_password(FAST, "another password", stored) == PasswordRejected()


def test_a_hash_made_with_older_parameters_verifies_and_is_replaced() -> None:
    stored = hash_password(FAST, "a password")
    stronger = PasswordHashParameters(memory_kib=128, time_cost=2, parallelism=1)

    result = check_password(stronger, "a password", stored)

    assert isinstance(result, PasswordAccepted)
    assert result.new_hash is not None
    assert "m=128,t=2,p=1" in result.new_hash
    assert check_password(stronger, "a password", result.new_hash) == PasswordAccepted(None)


def test_a_wrong_password_is_never_replaced_even_with_outdated_parameters() -> None:
    stored = hash_password(FAST, "a password")
    stronger = PasswordHashParameters(memory_kib=128, time_cost=2, parallelism=1)

    assert check_password(stronger, "nope", stored) == PasswordRejected()


def test_a_long_password_is_not_truncated() -> None:
    stored = hash_password(FAST, "x" * 100 + "A")

    assert check_password(FAST, "x" * 100 + "B", stored) == PasswordRejected()


@pytest.mark.parametrize(
    "memory_kib, time_cost, parallelism", [(64, 0, 1), (64, 1, 0), (7, 1, 1), (15, 1, 2)]
)
def test_parameters_below_argon2s_minimum_are_refused(
    memory_kib: int, time_cost: int, parallelism: int
) -> None:
    with pytest.raises(ValueError, match="Argon2"):
        PasswordHashParameters(memory_kib, time_cost, parallelism)


@pytest.mark.parametrize(
    "budget_mib, processes, expected",
    [
        (256, 1, 13),  # 262144 KiB // 19456
        (256, 2, 6),  # the budget is shared by the processes
        (19, 1, 1),  # a budget too small for one hash still allows one
        (1024, 4, 13),
        (256, 0, 13),  # a count of processes below 1 is read as 1
    ],
)
def test_the_concurrency_is_the_budget_over_the_memory_per_hash_over_the_processes(
    budget_mib: int, processes: int, expected: int
) -> None:
    assert concurrent_hashes_allowed(PasswordHashParameters(), budget_mib, processes) == expected


def test_the_hashing_value_hashes_and_checks_in_a_thread_within_the_budget() -> None:
    async def scenario() -> tuple[str, object, object, object]:
        hashing = create_password_hashing(FAST, memory_budget_mib=1, processes=1)
        stored = await hashing.hash("a password")
        return (
            stored,
            await hashing.check("a password", stored),
            await hashing.check("wrong", stored),
            await hashing.check_unknown_account("a password"),
        )

    stored, right, wrong, unknown = asyncio.run(scenario())

    assert stored.startswith(PHC_PREFIX)
    assert right == PasswordAccepted(None)
    assert wrong == PasswordRejected()
    assert unknown == PasswordRejected()


def test_the_semaphore_is_sized_from_the_budget() -> None:
    hashing = create_password_hashing(PasswordHashParameters(), 256, 2)

    assert hashing.semaphore._value == 6  # noqa: SLF001 - the size is the point of the test


def test_the_dummy_hash_has_the_configured_parameters() -> None:
    hashing = create_password_hashing(FAST, 1, 1)

    assert "m=64,t=1,p=1" in hashing.dummy_hash


@pytest.mark.req("CTR-R15")
def test_every_password_vector_of_the_contract_verifies() -> None:
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))["passwords"]

    assert vectors
    for vector in vectors:
        result = check_password(FAST, vector["password"], vector["phc"])
        assert vector["phc"].startswith(PHC_PREFIX)
        assert isinstance(result, PasswordAccepted)
        assert check_password(FAST, vector["password"] + "!", vector["phc"]) == PasswordRejected()
