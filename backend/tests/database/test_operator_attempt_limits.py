"""The limits on the attempts of an operator's sign-in, on a real database (BKO-R8, ADR-0085).

What a request shows is checked by the conformance suite (`CONF-OPS-013` to `CONF-OPS-015`); here,
what only the database, the clock or the work done shows.
"""

import time
from collections.abc import Iterator

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordCheck, PasswordHashing
from sqlalchemy.ext.asyncio import AsyncSession
from test_operator_sign_in import (
    ADDRESS,
    FACTOR,
    OPERATOR_ID,
    WRONG_PASSPHRASE,
    Enrolled,
    add_enrolled_operator,
    give_password,
    post,
    recovery,
    refusal,
    settings_for,
)

from app.backoffice import create_backoffice_app
from app.core.config import Settings
from app.main import create_app
from app.platform.operators.sign_in import OperatorPassword, find_credential

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

LIMITED = (429, "too_many_requests")
UNAVAILABLE = (503, "service_unavailable")
WRONG_CODE = recovery("AAAA-AAAA-AAAA-AAAA-AAAA-AAAA")


@pytest.fixture(autouse=True)
def window_with_time_left(cloned_database: ClonedDatabase) -> None:
    """Wait for the next window when the current one is about to end: a test that counts must not
    straddle two. The windows are cut from the database's clock."""
    ((left,),) = owner_query(
        cloned_database, "SELECT 900 - extract(epoch FROM clock_timestamp()) % 900"
    )
    seconds = float(str(left))
    if seconds < 15:
        time.sleep(seconds + 0.5)


@pytest.fixture
def operator(cloned_database: ClonedDatabase) -> Enrolled:
    return add_enrolled_operator(cloned_database)


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with client_with(cloned_database) as client:
        yield client


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The hashes the process checked a password against, the dummy one included."""
    checked: list[str] = []
    check = PasswordHashing.check

    async def counted(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
        checked.append(stored_hash)
        return await check(self, password, stored_hash)

    monkeypatch.setattr(PasswordHashing, "check", counted)
    return checked


def client_with(database: ClonedDatabase, **changes: object) -> TestClient:
    settings: Settings = settings_for(database).model_copy(update=changes)
    return TestClient(create_backoffice_app(settings), headers=CSRF_PROOF)


def counters(database: ClonedDatabase) -> list[tuple[str, int]]:
    rows = owner_query(database, "SELECT key, count FROM rate_limit_counters ORDER BY key")
    return [(str(key), int(str(total))) for key, total in rows]


def end_windows(database: ClonedDatabase) -> None:
    """Move every counter one window back, as if 15 minutes had passed."""
    owner_query(
        database,
        "UPDATE rate_limit_counters SET window_start = window_start - interval '15 minutes',"
        " window_end = window_end - interval '15 minutes'",
    )


def wrong_passwords(api: TestClient, times: int) -> list[httpx.Response]:
    return [give_password(api, password=WRONG_PASSPHRASE) for _ in range(times)]


@pytest.mark.req("CASE-OPS-017")
@pytest.mark.req("BKO-R8")
@pytest.mark.parametrize("email", [ADDRESS, "nobody@example.org"], ids=["operator", "unknown"])
def test_the_sixth_attempt_at_a_password_is_refused_before_any_password_is_checked(
    api: TestClient, operator: Enrolled, checks: list[str], email: str
) -> None:
    for _ in range(5):
        refused = give_password(api, password=WRONG_PASSPHRASE, email=email)
        assert refusal(refused) == (401, "unauthenticated")

    assert refusal(give_password(api, email=email)) == LIMITED
    assert len(checks) == 5


@pytest.mark.req("CASE-OPS-018")
@pytest.mark.req("BKO-R8")
def test_the_refusal_of_passwords_ends_with_its_window(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    refused = wrong_passwords(api, 6)[-1]

    assert refusal(refused) == LIMITED
    assert 1 <= int(refused.headers["retry-after"]) <= 900
    end_windows(cloned_database)
    assert give_password(api).status_code == 204


@pytest.mark.req("CASE-OPS-018")
@pytest.mark.req("BKO-R8")
def test_the_refusal_of_codes_ends_with_its_window_and_uses_no_code_up(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    right = recovery(operator.recovery_codes[0])
    give_password(api)
    for _ in range(5):
        assert refusal(post(api, FACTOR, WRONG_CODE)) == (403, "incorrect_second_factor")

    assert refusal(post(api, FACTOR, right)) == LIMITED
    end_windows(cloned_database)
    assert post(api, FACTOR, right).status_code == 200


@pytest.mark.req("BKO-R8")
def test_a_code_without_a_pending_sign_in_is_counted_against_nobody(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    for _ in range(6):
        assert refusal(post(api, FACTOR, WRONG_CODE)) == (401, "operator_session_required")

    assert counters(cloned_database) == []


@pytest.mark.req("CASE-OPS-018")
@pytest.mark.req("BKO-R8")
def test_one_client_address_that_tries_many_emails_is_refused_and_writes_no_more_counters(
    cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    with client_with(cloned_database, rate_limit_operator_address_max=5) as api:
        answers = [give_password(api, email=f"nobody-{n}@example.org") for n in range(8)]

    assert [answer.status_code for answer in answers] == [401] * 5 + [429] * 3
    # One counter for the client address and one for each email of the five allowed attempts.
    assert sorted(total for _, total in counters(cloned_database)) == [1, 1, 1, 1, 1, 8]


@pytest.mark.req("CASE-OPS-017")
@pytest.mark.req("BKO-R8")
def test_the_public_sign_in_and_the_operators_share_no_counter(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    wrong = {"email": ADDRESS, "password": WRONG_PASSPHRASE}
    with TestClient(create_app(settings_for(cloned_database)), headers=CSRF_PROOF) as public:
        assert public.post("/api/auth/sign-in", json=wrong).status_code == 401
    assert give_password(api, password=WRONG_PASSPHRASE).status_code == 401

    # Three of the public sign-in (client address, email, the pair) and two of the operators'.
    assert [total for _, total in counters(cloned_database)] == [1] * 5


@pytest.mark.req("CASE-OPS-017")
@pytest.mark.req("BKO-R8")
def test_a_password_is_counted_before_the_operator_is_read_and_it_is_checked(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    at_read: list[list[int]] = []
    committed: list[list[int]] = []
    check = PasswordHashing.check

    async def observed_read(session: AsyncSession, address: str) -> OperatorPassword | None:
        at_read.append([total for _, total in counters(cloned_database)])
        return await find_credential(session, address)

    async def observed(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
        committed.append([total for _, total in counters(cloned_database)])
        return await check(self, password, stored_hash)

    monkeypatch.setattr("app.platform.operators.sign_in_routes.find_credential", observed_read)
    monkeypatch.setattr(PasswordHashing, "check", observed)

    give_password(api)

    assert at_read == [[1, 1]]
    assert committed == [[1, 1]]


@pytest.mark.req("CASE-OPS-017")
@pytest.mark.req("BKO-R8")
def test_a_right_code_is_counted_even_when_its_sign_in_is_taken_back(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class EventNotWrittenError(Exception):
        pass

    async def failing_record(*_arguments: object, **_options: object) -> None:
        raise EventNotWrittenError

    give_password(api)
    before = counters(cloned_database)
    monkeypatch.setattr("app.platform.operators.sign_in.record_event", failing_record)
    with pytest.raises(EventNotWrittenError):
        post(api, FACTOR, recovery(operator.recovery_codes[0]))

    added = set(counters(cloned_database)) - set(before)
    assert [total for _, total in added] == [1]


@pytest.mark.req("BKO-R8")
def test_an_email_that_is_no_address_counts_against_the_client_address_alone(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    for email in ("not an address", "le\x00a@example.org"):
        assert refusal(give_password(api, email=email)) == (401, "unauthenticated")

    assert [total for _, total in counters(cloned_database)] == [2]


@pytest.mark.req("CASE-OPS-017")
@pytest.mark.req("BKO-R8")
def test_the_counters_hold_neither_the_address_nor_the_identifier_of_an_operator(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    give_password(api)
    post(api, FACTOR, WRONG_CODE)

    keys = [key for key, _ in counters(cloned_database)]
    assert len(keys) == 3
    for key in keys:
        assert ADDRESS not in key
        assert str(OPERATOR_ID) not in key


@pytest.mark.req("CASE-OPS-017")
@pytest.mark.req("BKO-R8")
@pytest.mark.parametrize("fault", ["store", "secret"])
def test_without_the_limiter_both_steps_refuse_and_do_nothing(
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    checks: list[str],
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    right = recovery(operator.recovery_codes[0])
    with client_with(cloned_database) as api:
        give_password(api)
        checks.clear()
        if fault == "store":
            owner_query(cloned_database, "ALTER TABLE rate_limit_counters RENAME TO elsewhere")
        else:
            # What production without `APP_RATE_LIMIT_SECRET` gives.
            monkeypatch.setattr(Settings, "rate_limit_secret_bytes", lambda _self: None)

        refused = give_password(api)
        assert refusal(refused) == UNAVAILABLE
        assert refused.headers["cache-control"] == "no-store"
        assert refusal(post(api, FACTOR, right)) == UNAVAILABLE

    assert checks == []
    assert owner_query(
        cloned_database,
        "SELECT cardinality(recovery_code_hashes) FROM operator_factors"
        " WHERE type = 'recovery_codes'",
    ) == [(10,)]
