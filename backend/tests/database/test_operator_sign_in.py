# ruff: noqa: S608 - the SQL of these tests is built from constants of this file
"""An active operator signs in and out through the operators' API, on a real database (ADR-0116).

Each test works on its own copy of the migrated database, where an enrolled operator is written
as the owner role. What a request shows is checked by the conformance suite; here, what only the
database, the clock or an operator's status shows.
"""

import datetime as dt
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier
from typing import cast

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import (
    PasswordAccepted,
    PasswordCheck,
    PasswordHashing,
    PasswordHashParameters,
    check_password,
    hash_password,
)
from foundation_auth.second_factor import (
    TotpEncryptionKey,
    current_totp_code,
    encrypt_totp_secret,
    hash_recovery_code,
    issue_recovery_codes,
)
from foundation_auth.tokens import hash_token
from pydantic import SecretStr

from app.backoffice import create_backoffice_app
from app.core.clock import utc_now
from app.core.config import Environment, Settings

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

SIGN_IN = "/api/operator/auth/sign-in"
FACTOR = "/api/operator/auth/sign-in/factor"
SESSION = "/api/operator/auth/session"
SIGN_OUT = "/api/operator/auth/sign-out"
PENDING_COOKIE = "operator-sign-in"
SESSION_COOKIE = "operator-session"
PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
WRONG_PASSPHRASE = PASSPHRASE.upper()
ADDRESS = "lea@example.org"
OPERATOR_ID = uuid.UUID("018f0000-0000-7000-8000-000000000001")
FACTOR_ID = uuid.UUID("018f0000-0000-7000-8000-000000000002")
SECRET = b"12345678901234567890"
KEY = TotpEncryptionKey(b"development-operator-totp-key-32")
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)


@dataclass(frozen=True)
class Enrolled:
    """An active operator, with the recovery codes they were shown."""

    recovery_codes: tuple[str, ...]


def settings_for(database: ClonedDatabase) -> Settings:
    return Settings(
        environment=Environment.TEST,
        database_url=SecretStr(database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
    )


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    application = create_backoffice_app(settings_for(cloned_database))
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


@pytest.fixture
def operator(cloned_database: ClonedDatabase) -> Enrolled:
    return add_enrolled_operator(cloned_database)


def add_enrolled_operator(database: ClonedDatabase) -> Enrolled:
    codes = issue_recovery_codes()
    encrypted = encrypt_totp_secret(KEY, FACTOR_ID, SECRET)
    hashes = ", ".join(f"decode('{code.code_hash.hex()}', 'hex')" for code in codes)
    for statement in (
        "INSERT INTO operators (id, email, display_name, role, status, language)"
        f" VALUES ('{OPERATOR_ID}', '{ADDRESS}', 'Léa', 'lead', 'active', 'en')",
        "INSERT INTO operator_credentials (operator_id, password_hash)"
        f" VALUES ('{OPERATOR_ID}', '{hash_password(CHEAP, PASSPHRASE)}')",
        "INSERT INTO operator_factors"
        " (id, operator_id, type, encrypted_secret, key_id, last_accepted_step)"
        f" VALUES ('{FACTOR_ID}', '{OPERATOR_ID}', 'totp',"
        f" decode('{encrypted.encrypted_secret.hex()}', 'hex'), '{encrypted.key_id}', 1)",
        "INSERT INTO operator_factors (id, operator_id, type, recovery_code_hashes)"
        f" VALUES (gen_random_uuid(), '{OPERATOR_ID}', 'recovery_codes', ARRAY[{hashes}])",
    ):
        owner_query(database, statement)
    return Enrolled(tuple(code.value for code in codes))


def post(api: TestClient, path: str, body: dict[str, str] | None = None) -> httpx.Response:
    return cast(httpx.Response, api.post(path, json=body))


def give_password(
    api: TestClient, password: str = PASSPHRASE, email: str = ADDRESS
) -> httpx.Response:
    return post(api, SIGN_IN, {"email": email, "password": password})


def totp() -> dict[str, str]:
    return {"second_factor": "totp", "code": current_totp_code(SECRET, utc_now())}


def recovery(code: str) -> dict[str, str]:
    return {"second_factor": "recovery_code", "code": code}


def sign_in(api: TestClient, proof: dict[str, str] | None = None) -> httpx.Response:
    assert give_password(api).status_code == 204
    answer = post(api, FACTOR, proof or totp())
    assert answer.status_code == 200
    return answer


def read_session(api: TestClient) -> httpx.Response:
    return cast(httpx.Response, api.get(SESSION))


def count(database: ClonedDatabase, table: str) -> int:
    return int(str(owner_query(database, f"SELECT count(*) FROM {table}")[0][0]))


def codes_left(database: ClonedDatabase) -> int:
    ((left,),) = owner_query(
        database,
        "SELECT cardinality(recovery_code_hashes) FROM operator_factors"
        " WHERE type = 'recovery_codes'",
    )
    return int(str(left))


def end_windows(database: ClonedDatabase) -> None:
    """Move every counter one window back, as if 15 minutes had passed."""
    owner_query(
        database,
        "UPDATE rate_limit_counters SET window_start = window_start - interval '15 minutes',"
        " window_end = window_end - interval '15 minutes'",
    )


def wait_for_time_in_window(database: ClonedDatabase) -> None:
    """Wait for the next window of the attempts when the current one is about to end: a test that
    counts must not straddle two. The windows are cut from the database's clock."""
    ((left,),) = owner_query(database, "SELECT 900 - extract(epoch FROM clock_timestamp()) % 900")
    seconds = float(str(left))
    if seconds < 15:
        time.sleep(seconds + 0.5)


def refusal(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["code"]


def suspend(database: ClonedDatabase) -> None:
    owner_query(database, "UPDATE operators SET status = 'suspended', suspended_at = now()")


@pytest.mark.req("CASE-OPS-011")
@pytest.mark.req("BKO-R3")
def test_the_right_password_leaves_a_pending_sign_in_and_no_session(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    before = utc_now()

    answer = give_password(api, email=" Lea@Example.org ")

    assert answer.status_code == 204
    ((stored, expires_at),) = owner_query(
        cloned_database,
        "SELECT encode(token_hash, 'hex'), expires_at FROM operator_pending_sign_ins",
    )
    assert stored == (hash_token(answer.cookies[PENDING_COOKIE]) or b"").hex()
    lifetime = cast(dt.datetime, expires_at) - before
    assert dt.timedelta(minutes=5) <= lifetime < dt.timedelta(minutes=5, seconds=30)
    assert count(cloned_database, "operator_sessions") == 0
    assert count(cloned_database, "audit_events") == 0
    assert refusal(read_session(api)) == (401, "operator_session_required")


@pytest.mark.req("CASE-OPS-011")
def test_the_token_of_a_pending_sign_in_is_not_the_token_of_a_session(
    api: TestClient, operator: Enrolled
) -> None:
    pending = give_password(api).cookies[PENDING_COOKIE]
    api.cookies.set(SESSION_COOKIE, pending)

    assert refusal(read_session(api)) == (401, "operator_session_required")


@pytest.mark.req("CASE-OPS-011")
def test_the_second_factor_writes_the_session_and_its_event_and_ends_the_pending_sign_in(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    before = utc_now()

    answer = sign_in(api)

    ((stored, factor, created, seen, proved, expires),) = owner_query(
        cloned_database,
        "SELECT encode(token_hash, 'hex'), second_factor, created_at, last_seen_at,"
        " second_factor_proved_at, expires_at FROM operator_sessions",
    )
    assert stored == (hash_token(answer.cookies[SESSION_COOKIE]) or b"").hex()
    assert factor == "totp"
    assert before <= cast(dt.datetime, created) == seen == proved
    assert cast(dt.datetime, expires) - cast(dt.datetime, created) == dt.timedelta(hours=12)
    assert count(cloned_database, "operator_pending_sign_ins") == 0
    # The sign-in is no change of the operator: the version that `If-Match` compares stays.
    assert owner_query(cloned_database, "SELECT last_sign_in_at, version FROM operators") == [
        (created, 1)
    ]
    assert owner_query(
        cloned_database,
        "SELECT action, actor_type, actor_id, target_type, target_id, details::text"
        " FROM audit_events",
    ) == [
        (
            "access.operator_signed_in",
            "operator",
            OPERATOR_ID,
            "operator",
            OPERATOR_ID,
            '{"second_factor": "totp"}',
        )
    ]


@pytest.mark.req("CASE-OPS-011")
def test_a_recovery_code_signs_in_and_only_its_hash_is_taken_out(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    used, *left = operator.recovery_codes

    sign_in(api, recovery(used))

    ((hashes,),) = owner_query(
        cloned_database,
        "SELECT recovery_code_hashes FROM operator_factors WHERE type = 'recovery_codes'",
    )
    assert [bytes(stored) for stored in cast(list[bytes], hashes)] == [
        hash_recovery_code(code) for code in left
    ]
    assert owner_query(
        cloned_database, "SELECT second_factor, details::text FROM operator_sessions, audit_events"
    ) == [("recovery_code", '{"second_factor": "recovery_code"}')]


@pytest.mark.req("CASE-OPS-011")
def test_an_event_that_cannot_be_written_takes_the_sign_in_back(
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
    proof = recovery(operator.recovery_codes[0])
    with monkeypatch.context() as patched:
        patched.setattr("app.platform.operators.sign_in.record_event", failing_record)
        with pytest.raises(EventNotWrittenError):
            post(api, FACTOR, proof)

    assert count(cloned_database, "operator_sessions") == 0
    # The code and the pending sign-in are as they were.
    assert post(api, FACTOR, proof).status_code == 200


@pytest.mark.req("CASE-OPS-012")
@pytest.mark.req("BKO-R2")
@pytest.mark.parametrize("status", ["invited", "suspended"])
def test_an_operator_who_is_not_active_gets_the_answer_of_a_wrong_password(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled, status: str
) -> None:
    wrong = give_password(api, password=WRONG_PASSPHRASE)
    suspended_at = "now()" if status == "suspended" else "NULL"
    owner_query(
        cloned_database, f"UPDATE operators SET status = '{status}', suspended_at = {suspended_at}"
    )

    refused = give_password(api)

    assert refusal(refused) == refusal(wrong) == (401, "unauthenticated")
    shown = {**refused.json(), "request_id": None}
    assert shown == {**wrong.json(), "request_id": None}
    assert "set-cookie" not in refused.headers
    assert count(cloned_database, "operator_pending_sign_ins") == 0


@pytest.mark.req("CASE-OPS-016")
@pytest.mark.req("BKO-R2")
@pytest.mark.parametrize(
    ("email", "change"),
    [
        (ADDRESS, None),
        ("nobody@example.org", None),
        ("not an address", None),
        ("le\x00a@example.org", None),
        (ADDRESS, "UPDATE operators SET status = 'suspended', suspended_at = now()"),
        (ADDRESS, "DELETE FROM operator_credentials"),
    ],
    ids=["wrong password", "unknown", "not an address", "NUL", "suspended", "no password"],
)
def test_every_refused_sign_in_costs_the_check_of_one_password(  # noqa: PLR0913 - four fixtures, two inputs
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    email: str,
    change: str | None,
) -> None:
    if change is not None:
        owner_query(cloned_database, change)
    checked: list[str] = []
    check = PasswordHashing.check

    async def counted(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
        checked.append(stored_hash)
        return await check(self, password, stored_hash)

    monkeypatch.setattr(PasswordHashing, "check", counted)

    refused = give_password(api, password=WRONG_PASSPHRASE, email=email)

    assert refusal(refused) == (401, "unauthenticated")
    assert len(checked) == 1


@pytest.mark.req("CASE-OPS-012")
@pytest.mark.req("BKO-R2")
@pytest.mark.parametrize(
    "change",
    [
        "UPDATE operators SET status = 'suspended', suspended_at = now()",
        "UPDATE operator_credentials SET password_hash = password_hash || 'x'",
    ],
    ids=["suspended", "password replaced"],
)
def test_a_change_made_while_the_password_is_checked_refuses_the_sign_in(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    check = PasswordHashing.check

    async def then_changed(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
        checked = await check(self, password, stored_hash)
        owner_query(cloned_database, change)
        return checked

    monkeypatch.setattr(PasswordHashing, "check", then_changed)

    refused = give_password(api)

    assert refusal(refused) == (401, "unauthenticated")
    assert "set-cookie" not in refused.headers
    assert count(cloned_database, "operator_pending_sign_ins") == 0


def test_a_password_too_long_to_be_one_is_refused_before_it_is_checked(
    api: TestClient, operator: Enrolled
) -> None:
    refused = give_password(api, password="x" * 1025)

    assert refusal(refused) == (422, "validation_failed")


@pytest.mark.req("CASE-OPS-012")
@pytest.mark.req("BKO-R2")
def test_a_suspension_ends_a_sign_in_under_way_and_an_open_session(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    give_password(api)
    suspend(cloned_database)

    assert refusal(read_session(api)) == (401, "operator_session_required")
    assert refusal(post(api, FACTOR, totp())) == (401, "operator_session_required")
    assert count(cloned_database, "operator_sessions") == 1


def age_pending(database: ClonedDatabase, age: str) -> None:
    owner_query(
        database,
        f"UPDATE operator_pending_sign_ins SET created_at = created_at - interval '{age}',"
        f" expires_at = expires_at - interval '{age}'",
    )


@pytest.mark.req("CASE-OPS-013")
def test_a_pending_sign_in_ends_after_five_minutes(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    give_password(api)
    age_pending(cloned_database, "5 minutes")
    assert refusal(post(api, FACTOR, totp())) == (401, "operator_session_required")

    give_password(api)
    age_pending(cloned_database, "4 minutes")
    assert post(api, FACTOR, totp()).status_code == 200


def age_session(database: ClonedDatabase, *, last_use: str, sign_in: str) -> None:
    """Move the session's instants as if it had been used and opened that long ago."""
    owner_query(
        database,
        f"UPDATE operator_sessions SET last_seen_at = now() - interval '{last_use}',"
        f" created_at = now() - interval '{sign_in}',"
        f" expires_at = now() - interval '{sign_in}' + interval '12 hours'",
    )


@pytest.mark.req("CASE-OPS-013")
@pytest.mark.req("BKO-R6")
@pytest.mark.parametrize(
    ("last_use", "opened", "status"),
    [
        ("29 minutes", "29 minutes", 200),
        ("30 minutes", "30 minutes", 401),
        ("1 second", "11 hours 59 minutes", 200),
        ("1 second", "12 hours", 401),
    ],
)
def test_a_session_ends_after_thirty_idle_minutes_and_after_twelve_hours_in_any_case(  # noqa: PLR0913 - two fixtures, three inputs
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    last_use: str,
    opened: str,
    status: int,
) -> None:
    sign_in(api)
    age_session(cloned_database, last_use=last_use, sign_in=opened)

    assert read_session(api).status_code == status


@pytest.mark.req("CASE-OPS-013")
@pytest.mark.req("BKO-R6")
def test_a_shorter_lifetime_set_by_the_deployment_is_the_one_applied(
    cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    settings = settings_for(cloned_database).model_copy(
        update={
            "operator_session_idle_lifetime_seconds": 300,
            "operator_session_absolute_lifetime_seconds": 600,
        }
    )
    with TestClient(create_backoffice_app(settings), headers=CSRF_PROOF) as api:
        sign_in(api)

        assert owner_query(
            cloned_database, "SELECT expires_at - created_at FROM operator_sessions"
        ) == [(dt.timedelta(minutes=10),)]
        assert read_session(api).status_code == 200
        owner_query(
            cloned_database,
            "UPDATE operator_sessions SET last_seen_at = now() - interval '5 minutes'",
        )
        assert read_session(api).status_code == 401


@pytest.mark.req("CASE-OPS-013")
@pytest.mark.req("BKO-R6")
def test_the_last_use_of_a_session_is_written_a_minute_late_at_most(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api)

    def seconds_since_last_use() -> float:
        rows = owner_query(
            cloned_database,
            "SELECT extract(epoch FROM clock_timestamp() - last_seen_at) FROM operator_sessions",
        )
        return float(str(rows[0][0]))

    age_session(cloned_database, last_use="50 seconds", sign_in="1 hour")
    read_session(api)
    assert seconds_since_last_use() >= 50

    age_session(cloned_database, last_use="60 seconds", sign_in="1 hour")
    read_session(api)
    assert seconds_since_last_use() < 30


@pytest.mark.req("CASE-OPS-014")
def test_signing_in_again_ends_the_session_the_browser_had_and_no_other(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    first, second, third, *_ = operator.recovery_codes
    sign_in(api, recovery(first))
    api.cookies.clear()
    replaced = sign_in(api, recovery(second)).cookies[SESSION_COOKIE]

    sign_in(api, recovery(third))

    assert count(cloned_database, "operator_sessions") == 2
    api.cookies.clear()
    api.cookies.set(SESSION_COOKIE, replaced)
    assert read_session(api).status_code == 401


@pytest.mark.req("CASE-OPS-014")
def test_signing_out_deletes_the_session_of_the_browser_and_no_other(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    other = api.cookies[SESSION_COOKIE]
    api.cookies.clear()
    sign_in(api, recovery(operator.recovery_codes[1]))

    assert post(api, SIGN_OUT).status_code == 204

    assert owner_query(
        cloned_database, "SELECT encode(token_hash, 'hex') FROM operator_sessions"
    ) == [((hash_token(other) or b"").hex(),)]


def both_at_once(send: Callable[[int], httpx.Response]) -> list[int]:
    """The statuses of two requests that leave together, lowest first."""
    barrier = Barrier(2)

    def one(index: int) -> int:
        barrier.wait(timeout=10)
        return send(index).status_code

    with ThreadPoolExecutor(2) as threads:
        return sorted(threads.map(one, range(2)))


@pytest.mark.req("CASE-OPS-015")
@pytest.mark.parametrize("second_factor", ["totp", "recovery_code"])
def test_one_code_given_to_two_pending_sign_ins_at_once_opens_one_session(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled, second_factor: str
) -> None:
    proof = totp() if second_factor == "totp" else recovery(operator.recovery_codes[0])
    tokens = [give_password(api).cookies[PENDING_COOKIE] for _ in range(2)]
    api.cookies.clear()

    def prove(index: int) -> httpx.Response:
        cookie = {"Cookie": f"{PENDING_COOKIE}={tokens[index]}"}
        return cast(httpx.Response, api.post(FACTOR, json=proof, headers=cookie))

    assert both_at_once(prove) == [200, 403]
    assert count(cloned_database, "operator_sessions") == 1


@pytest.mark.req("CASE-OPS-015")
def test_two_codes_given_to_one_pending_sign_in_at_once_open_one_session(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    cookie = {"Cookie": f"{PENDING_COOKIE}={give_password(api).cookies[PENDING_COOKIE]}"}
    api.cookies.clear()

    def prove(index: int) -> httpx.Response:
        proof = recovery(operator.recovery_codes[index])
        return cast(httpx.Response, api.post(FACTOR, json=proof, headers=cookie))

    assert both_at_once(prove) == [200, 401]
    assert count(cloned_database, "operator_sessions") == 1
    # The code of the refused request is still usable.
    assert codes_left(cloned_database) == 9


def test_a_code_of_any_confirmed_authenticator_signs_in_and_one_of_another_never(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    secret = b"another secret of 20"
    added = uuid.UUID("018f0000-0000-7000-8000-000000000003")
    encrypted = encrypt_totp_secret(KEY, added, secret)
    owner_query(
        cloned_database,
        "INSERT INTO operator_factors (id, operator_id, type, encrypted_secret, key_id)"
        f" VALUES ('{added}', '{OPERATOR_ID}', 'totp',"
        f" decode('{encrypted.encrypted_secret.hex()}', 'hex'), '{encrypted.key_id}')",
    )
    give_password(api)
    proof = {"second_factor": "totp", "code": current_totp_code(secret, utc_now())}

    assert refusal(post(api, FACTOR, proof)) == (403, "incorrect_second_factor")

    owner_query(
        cloned_database, f"UPDATE operator_factors SET last_accepted_step = 1 WHERE id = '{added}'"
    )
    assert post(api, FACTOR, proof).status_code == 200
    # Only the authenticator that gave the code has used its step.
    assert owner_query(
        cloned_database,
        "SELECT id FROM operator_factors WHERE type = 'totp' AND last_accepted_step > 1",
    ) == [(added,)]


def test_a_hash_made_with_old_parameters_is_replaced_by_the_sign_in(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    old = hash_password(
        PasswordHashParameters(memory_kib=32, time_cost=1, parallelism=1), PASSPHRASE
    )
    owner_query(cloned_database, f"UPDATE operator_credentials SET password_hash = '{old}'")

    assert give_password(api).status_code == 204

    ((stored,),) = owner_query(cloned_database, "SELECT password_hash FROM operator_credentials")
    assert stored != old
    assert check_password(CHEAP, PASSPHRASE, str(stored)) == PasswordAccepted(None)
