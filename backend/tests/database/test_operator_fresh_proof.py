"""An operator proves the second factor again, on a real database (BKO-R6, ADR-0116).

The tests add a sensitive route of their own to the application, which does nothing but run.
The operators' own are tested in `test_operator_own_access.py`. What a request to the proof's address shows is checked by the conformance suite
(`CONF-OPS-016` to `CONF-OPS-018`); here, what only the database or the clock shows.
"""

import asyncio
import datetime as dt
import uuid
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Annotated, cast

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi import Depends
from fastapi.testclient import TestClient
from foundation_auth.second_factor import TotpEncryptionKey
from foundation_auth.sessions import SessionLifetimes
from foundation_auth.tokens import hash_token
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from test_operator_sign_in import (
    FACTOR,
    OPERATOR_ID,
    PENDING_COOKIE,
    SESSION_COOKIE,
    SIGN_OUT,
    Enrolled,
    add_enrolled_operator,
    both_at_once,
    codes_left,
    end_windows,
    give_password,
    post,
    read_session,
    recovery,
    refusal,
    settings_for,
    sign_in,
    suspend,
    totp,
    wait_for_time_in_window,
)

from app.backoffice import create_backoffice_app
from app.core.config import Settings
from app.core.contract_route import api_router
from app.platform.operators.api import require_fresh_proof
from app.platform.operators.factors import SecondFactorProof, use_second_factor
from app.platform.operators.sessions import SignedInOperator, find_session

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

STEP_UP = "/api/operator/auth/step-up"
SENSITIVE = "/api/operator/tests/sensitive"
STEP_UP_REQUIRED = (403, "step_up_required")
SESSION_REQUIRED = (401, "operator_session_required")
INCORRECT = (403, "incorrect_second_factor")
WRONG_CODE = recovery("AAAA-AAAA-AAAA-AAAA-AAAA-AAAA")


@pytest.fixture(autouse=True)
def window_with_time_left(cloned_database: ClonedDatabase) -> None:
    wait_for_time_in_window(cloned_database)


@pytest.fixture
def operator(cloned_database: ClonedDatabase) -> Enrolled:
    return add_enrolled_operator(cloned_database)


@pytest.fixture
def runs() -> list[str]:
    """The operators for whom the sensitive route ran."""
    return []


@pytest.fixture
def api(cloned_database: ClonedDatabase, runs: list[str]) -> Iterator[TestClient]:
    application = create_backoffice_app(settings_for(cloned_database))
    router = api_router()

    @router.post(SENSITIVE, operation_id="tests_sensitive")
    async def sensitive(
        signed_in: Annotated[SignedInOperator, Depends(require_fresh_proof)],
    ) -> None:
        runs.append(str(signed_in.operator_id))

    application.include_router(router)
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


def age_proofs(database: ClonedDatabase, age: str) -> None:
    owner_query(
        database,
        f"UPDATE operator_sessions SET second_factor_proved_at = now() - interval '{age}'",  # noqa: S608 - a constant of this file
    )


def sessions(database: ClonedDatabase) -> dict[str, tuple[object, ...]]:
    """Every column a proof must leave alone, then the token and the instant it changes, by session."""
    rows = owner_query(
        database,
        "SELECT id, second_factor, created_at, expires_at, encode(token_hash, 'hex'),"
        " second_factor_proved_at FROM operator_sessions",
    )
    return {str(identifier): tuple(values) for identifier, *values in rows}


@pytest.mark.req("CASE-OPS-019")
@pytest.mark.req("BKO-R6")
def test_a_sensitive_request_runs_after_a_sign_in_and_is_refused_five_minutes_later(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled, runs: list[str]
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    assert post(api, SENSITIVE).status_code == 200

    age_proofs(cloned_database, "4 minutes 50 seconds")
    assert post(api, SENSITIVE).status_code == 200
    assert runs == [str(OPERATOR_ID)] * 2

    age_proofs(cloned_database, "5 minutes")
    refused = post(api, SENSITIVE)
    assert refusal(refused) == STEP_UP_REQUIRED
    assert refused.headers["cache-control"] == "no-store"
    assert len(runs) == 2
    # What is not sensitive still answers.
    assert read_session(api).status_code == 200


@pytest.mark.req("CASE-OPS-019")
@pytest.mark.req("BKO-R6")
@pytest.mark.parametrize("second_factor", ["totp", "recovery_code"])
def test_a_fresh_proof_lets_the_refused_request_run(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    runs: list[str],
    second_factor: str,
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    age_proofs(cloned_database, "1 hour")

    assert refusal(post(api, STEP_UP, WRONG_CODE)) == INCORRECT
    assert refusal(post(api, SENSITIVE)) == STEP_UP_REQUIRED
    proof = totp() if second_factor == "totp" else recovery(operator.recovery_codes[1])
    assert post(api, STEP_UP, proof).status_code == 200
    assert post(api, SENSITIVE).status_code == 200
    assert len(runs) == 1


@pytest.mark.req("CASE-OPS-019")
def test_a_sensitive_request_without_a_session_asks_for_one(
    api: TestClient, operator: Enrolled, runs: list[str]
) -> None:
    assert refusal(post(api, SENSITIVE)) == SESSION_REQUIRED
    assert runs == []


@pytest.mark.req("CASE-OPS-020")
def test_a_fresh_proof_changes_its_own_session_and_nothing_else_of_it(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    (other,) = sessions(cloned_database)
    api.cookies.clear()
    sign_in(api, recovery(operator.recovery_codes[1]))
    age_proofs(cloned_database, "1 hour")
    before = sessions(cloned_database)
    (own,) = set(before) - {other}

    answer = post(api, STEP_UP, totp())

    assert answer.status_code == 200
    after = sessions(cloned_database)
    assert after[other] == before[other]
    # The factor that signed in stays the recovery code.
    assert after[own][:-2] == before[own][:-2]
    assert after[own][-2] == (hash_token(answer.cookies[SESSION_COOKIE]) or b"").hex()
    assert str(after[own][-1]) > str(before[own][-1])
    assert answer.json() == read_session(api).json()


@pytest.mark.req("CASE-OPS-020")
def test_the_token_a_session_had_before_a_proof_opens_nothing(
    api: TestClient, operator: Enrolled
) -> None:
    copied = sign_in(api, recovery(operator.recovery_codes[0])).cookies[SESSION_COOKIE]

    assert post(api, STEP_UP, totp()).status_code == 200

    assert post(api, SENSITIVE).status_code == 200
    api.cookies.clear()
    api.cookies.set(SESSION_COOKIE, copied)
    assert refusal(read_session(api)) == SESSION_REQUIRED
    assert refusal(post(api, SENSITIVE)) == SESSION_REQUIRED


@pytest.mark.req("CASE-OPS-020")
@pytest.mark.parametrize("second_factor", ["totp", "recovery_code"])
def test_one_code_given_to_a_proof_and_to_a_sign_in_at_once_is_accepted_once(
    api: TestClient, operator: Enrolled, second_factor: str
) -> None:
    session = sign_in(api, recovery(operator.recovery_codes[0])).cookies[SESSION_COOKIE]
    pending = give_password(api).cookies[PENDING_COOKIE]
    proof = totp() if second_factor == "totp" else recovery(operator.recovery_codes[1])
    api.cookies.clear()
    requests = [(STEP_UP, f"{SESSION_COOKIE}={session}"), (FACTOR, f"{PENDING_COOKIE}={pending}")]

    def prove(index: int) -> httpx.Response:
        path, cookie = requests[index]
        return cast(httpx.Response, api.post(path, json=proof, headers={"Cookie": cookie}))

    assert both_at_once(prove) == [200, 403]


@pytest.mark.req("CASE-OPS-020")
@pytest.mark.parametrize("second_factor", ["totp", "recovery_code"])
def test_one_code_given_to_two_sessions_at_once_is_accepted_once(
    api: TestClient, operator: Enrolled, second_factor: str
) -> None:
    tokens = []
    for code in operator.recovery_codes[:2]:
        tokens.append(sign_in(api, recovery(code)).cookies[SESSION_COOKIE])
        api.cookies.clear()
    proof = totp() if second_factor == "totp" else recovery(operator.recovery_codes[2])

    def prove(index: int) -> httpx.Response:
        cookie = {"Cookie": f"{SESSION_COOKIE}={tokens[index]}"}
        return cast(httpx.Response, api.post(STEP_UP, json=proof, headers=cookie))

    assert both_at_once(prove) == [200, 403]


@pytest.mark.req("CASE-OPS-020")
def test_a_proof_that_cannot_be_written_gives_the_code_back(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    role = make_url(cloned_database.application_url).username
    owner_query(
        cloned_database,
        f"REVOKE UPDATE (second_factor_proved_at) ON operator_sessions FROM {role}",
    )

    with pytest.raises(ProgrammingError):
        post(api, STEP_UP, recovery(operator.recovery_codes[1]))

    assert codes_left(cloned_database) == 9


@pytest.mark.req("CASE-OPS-020")
@pytest.mark.parametrize("change", ["suspended", "signed out"])
def test_a_session_that_ends_before_the_code_is_checked_uses_no_code_up(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))

    async def ended_meanwhile(*_arguments: object) -> None:
        if change == "suspended":
            suspend(cloned_database)
        else:
            owner_query(cloned_database, "DELETE FROM operator_sessions")

    monkeypatch.setattr(
        "app.platform.operators.fresh_proof_routes.refuse_fresh_proof_attempt", ended_meanwhile
    )

    assert refusal(post(api, STEP_UP, recovery(operator.recovery_codes[1]))) == SESSION_REQUIRED
    assert codes_left(cloned_database) == 9


@pytest.mark.req("CASE-OPS-020")
def test_a_session_that_ends_once_it_is_read_uses_no_code_up(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def then_ended(
        session: AsyncSession, token: str | None, lifetimes: SessionLifetimes, now: dt.datetime
    ) -> SignedInOperator | None:
        found = await find_session(session, token, lifetimes, now)
        owner_query(cloned_database, "DELETE FROM operator_sessions")
        return found

    sign_in(api, recovery(operator.recovery_codes[0]))
    monkeypatch.setattr("app.platform.operators.fresh_proof.find_session", then_ended)

    assert refusal(post(api, STEP_UP, recovery(operator.recovery_codes[1]))) == SESSION_REQUIRED
    assert codes_left(cloned_database) == 9


def someone_waits_for_a_lock(database: ClonedDatabase) -> bool:
    return bool(
        owner_query(
            database,
            "SELECT 1 FROM pg_locks JOIN pg_stat_activity USING (pid)"
            " WHERE NOT granted AND datname = current_database()",
        )
    )


@pytest.mark.req("CASE-OPS-014")
def test_a_sign_out_that_waits_for_a_proof_ends_the_session(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    former = sign_in(api, recovery(operator.recovery_codes[0])).cookies[SESSION_COOKIE]
    signed_out: list[Future[httpx.Response]] = []

    async def then_signed_out(
        session: AsyncSession,
        operator_id: uuid.UUID,
        proof: SecondFactorProof,
        key: TotpEncryptionKey,
        now: dt.datetime,
    ) -> bool:
        # The proof holds the locks of the operator and of the session here.
        cookie = {"Cookie": f"{SESSION_COOKIE}={former}"}
        other_tab = TestClient(api.app, headers=CSRF_PROOF)
        signed_out.append(thread.submit(other_tab.post, SIGN_OUT, headers=cookie))
        async with asyncio.timeout(10):
            while not someone_waits_for_a_lock(cloned_database):  # noqa: ASYNC110 - the other side is the database
                await asyncio.sleep(0.02)
        return await use_second_factor(session, operator_id, proof, key, now)

    monkeypatch.setattr("app.platform.operators.fresh_proof.use_second_factor", then_signed_out)
    with ThreadPoolExecutor(1) as thread:
        proved = post(api, STEP_UP, totp())

    assert proved.status_code == 200
    assert signed_out[0].result().status_code == 204
    assert sessions(cloned_database) == {}
    assert refusal(read_session(api)) == SESSION_REQUIRED


@pytest.mark.req("CASE-OPS-021")
@pytest.mark.req("BKO-R8")
def test_the_sixth_proof_of_a_window_is_refused_and_uses_no_code_up(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    right = recovery(operator.recovery_codes[1])
    for _ in range(5):
        assert refusal(post(api, STEP_UP, WRONG_CODE)) == INCORRECT

    assert refusal(post(api, STEP_UP, right)) == (429, "too_many_requests")
    assert codes_left(cloned_database) == 9
    keys = [
        str(key) for (key,) in owner_query(cloned_database, "SELECT key FROM rate_limit_counters")
    ]
    assert not [key for key in keys if str(OPERATOR_ID) in key]

    end_windows(cloned_database)
    assert post(api, STEP_UP, right).status_code == 200


@pytest.mark.req("CASE-OPS-021")
@pytest.mark.req("BKO-R8")
def test_a_proof_is_counted_even_when_it_is_taken_back(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ProofNotWrittenError(Exception):
        pass

    counted: list[int] = []

    async def failing(*_arguments: object) -> bool:
        rows = owner_query(
            cloned_database,
            "SELECT count FROM rate_limit_counters WHERE key LIKE 'operator-fresh-proof:%'",
        )
        counted.extend(int(str(total)) for (total,) in rows)
        raise ProofNotWrittenError

    sign_in(api, recovery(operator.recovery_codes[0]))
    monkeypatch.setattr("app.platform.operators.fresh_proof.use_second_factor", failing)
    with pytest.raises(ProofNotWrittenError):
        post(api, STEP_UP, recovery(operator.recovery_codes[1]))

    assert counted == [1]


@pytest.mark.req("CASE-OPS-021")
@pytest.mark.req("BKO-R8")
@pytest.mark.parametrize("fault", ["store", "secret"])
def test_without_the_limiter_a_proof_is_refused_and_uses_no_code_up(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    if fault == "store":
        owner_query(cloned_database, "ALTER TABLE rate_limit_counters RENAME TO elsewhere")
    else:
        # What production without `APP_RATE_LIMIT_SECRET` gives.
        monkeypatch.setattr(Settings, "rate_limit_secret_bytes", lambda _self: None)

    refused = post(api, STEP_UP, recovery(operator.recovery_codes[1]))

    assert refusal(refused) == (503, "service_unavailable")
    assert refused.headers["cache-control"] == "no-store"
    assert codes_left(cloned_database) == 9
