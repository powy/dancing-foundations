"""The bearer sign-in on a real database: off by default, the token, the client name (ADR-0107).

Each test works on its own copy of the migrated database and drives the application's routes.
What is read back is read as the owner role.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordCheck, PasswordHashing
from foundation_auth.tokens import hash_token
from pydantic import SecretStr
from test_sign_in import (
    PASSPHRASE,
    cookie_value,
    create_account,
    events,
    new_address,
    sessions_of,
    sign_in,
)

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

BEARER_SIGN_IN = "/api/auth/sign-in/bearer"
CLIENT_NAME = "Pixel 9, Android 16"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
INSTANT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z")
PAIR_LIMIT = 3


@contextmanager
def api_with(database: ClonedDatabase, *, bearer_sessions_enabled: bool) -> Iterator[TestClient]:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        rate_limit_sign_in_pair_max=PAIR_LIMIT,
        bearer_sessions_enabled=bearer_sessions_enabled,
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        yield client


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with api_with(cloned_database, bearer_sessions_enabled=True) as client:
        yield client


def bearer_sign_in(
    api: TestClient, address: str, password: str = PASSPHRASE, client_name: str = CLIENT_NAME
) -> httpx.Response:
    response: httpx.Response = api.post(
        BEARER_SIGN_IN,
        json={"email": address, "password": password, "client_name": client_name},
    )
    return response


def stored_sessions(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(database, "SELECT transport, client_name FROM sessions ORDER BY id")


@pytest.mark.req("MOB-R11")
@pytest.mark.parametrize("is_body_valid", [True, False])
def test_with_the_setting_off_the_route_answers_404_and_opens_nothing(
    cloned_database: ClonedDatabase, is_body_valid: bool
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    valid = {"email": address, "password": PASSPHRASE, "client_name": CLIENT_NAME}

    with api_with(cloned_database, bearer_sessions_enabled=False) as api:
        response = api.post(BEARER_SIGN_IN, json=valid if is_body_valid else {"email": address})

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert "set-cookie" not in response.headers
    assert sessions_of(cloned_database, account_id) == 0
    assert events(cloned_database) == []
    assert owner_query(cloned_database, "SELECT key FROM rate_limit_counters") == []


@pytest.mark.req("MOB-R11")
@pytest.mark.req("MOB-R28")
@pytest.mark.req("CASE-AUTH-060")
def test_a_right_password_returns_a_token_and_stores_a_named_bearer_session(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    account_id = create_account(cloned_database, address)
    before = utc_now()

    response = bearer_sign_in(api, f" {address.upper()} ", client_name=f"  {CLIENT_NAME} ")

    assert response.status_code == 200
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"token", "expires_at", "account_id", "email"}
    assert (body["account_id"], body["email"]) == (account_id, address)
    assert TOKEN.fullmatch(body["token"])
    assert INSTANT.fullmatch(body["expires_at"])
    assert datetime.fromisoformat(body["expires_at"]) > before + timedelta(days=1)
    ((token_hash, expires_at),) = owner_query(
        cloned_database, "SELECT token_hash, expires_at FROM sessions"
    )
    assert token_hash == hash_token(body["token"])
    assert expires_at == datetime.fromisoformat(body["expires_at"])
    assert stored_sessions(cloned_database) == [("bearer", CLIENT_NAME)]
    assert events(cloned_database) == [
        ("auth.sign_in_succeeded", account_id, '{"method": "local"}')
    ]


@pytest.mark.req("CASE-AUTH-060")
def test_a_cookie_session_has_no_client_name(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    assert sign_in(api, address).status_code == 200

    assert stored_sessions(cloned_database) == [("cookie", None)]


@pytest.mark.req("CONF-AUTH-061")
def test_a_bearer_sign_in_leaves_the_session_of_a_cookie_alone(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    cookie = cookie_value(sign_in(api, address))
    api.cookies.clear()

    response = api.post(
        BEARER_SIGN_IN,
        json={"email": address, "password": PASSPHRASE, "client_name": CLIENT_NAME},
        headers={"Cookie": f"session={cookie}"},
    )

    assert response.status_code == 200
    assert stored_sessions(cloned_database) == [("cookie", None), ("bearer", CLIENT_NAME)]


@pytest.mark.req("CASE-AUTH-060")
def test_every_refusal_is_the_cookie_routes_and_stores_no_session(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    known = new_address()
    blocked = new_address()
    create_account(cloned_database, known)
    create_account(cloned_database, blocked, status="blocked")

    refused = [
        bearer_sign_in(api, known, "not the passphrase at all"),
        bearer_sign_in(api, new_address()),
        bearer_sign_in(api, blocked),
        bearer_sign_in(api, "not an address"),
    ]
    by_cookie = sign_in(api, known, "not the passphrase at all")

    expected = {**by_cookie.json(), "request_id": None}
    for response in refused:
        assert response.status_code == by_cookie.status_code == 401
        assert {**response.json(), "request_id": None} == expected
        assert response.headers["cache-control"] == "no-store"
    assert stored_sessions(cloned_database) == []
    assert {event[0] for event in events(cloned_database)} == {"auth.sign_in_failed"}
    assert len(events(cloned_database)) == len(refused) + 1


@pytest.mark.req("CASE-AUTH-007")
def test_an_unknown_account_costs_the_work_of_a_known_one(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    known, blocked = new_address(), new_address()
    create_account(cloned_database, known)
    create_account(cloned_database, blocked, status="blocked")
    checked: list[str] = []
    real_check = PasswordHashing.check

    async def check(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
        checked.append("dummy" if stored_hash == self.dummy_hash else "stored")
        return await real_check(self, password, stored_hash)

    monkeypatch.setattr(PasswordHashing, "check", check)

    for address in (known, new_address(), blocked, "not an address"):
        bearer_sign_in(api, address, "wrong password")

    assert checked == ["stored", "dummy", "dummy", "dummy"]


@pytest.mark.req("CONF-AUTH-062")
@pytest.mark.parametrize("change", [{"device_id": "an-identifier"}, {"password": "x" * 1025}])
def test_an_unknown_field_and_a_password_too_long_are_refused_before_any_work(
    api: TestClient, cloned_database: ClonedDatabase, change: dict[str, str]
) -> None:
    valid = {"email": new_address(), "password": PASSPHRASE, "client_name": CLIENT_NAME}

    response = api.post(BEARER_SIGN_IN, json={**valid, **change})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"
    assert owner_query(cloned_database, "SELECT key FROM rate_limit_counters") == []


@pytest.mark.req("CONF-AUTH-062")
def test_the_attempts_of_the_two_routes_are_counted_together(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    for attempt in range(PAIR_LIMIT):
        route = sign_in if attempt % 2 == 0 else bearer_sign_in
        assert route(api, address, "a wrong one").status_code == 401

    limited = [bearer_sign_in(api, address), sign_in(api, address)]

    assert [response.status_code for response in limited] == [429, 429]
    assert all(response.headers["retry-after"] for response in limited)
    assert stored_sessions(cloned_database) == []


@pytest.mark.req("MOB-R28")
@pytest.mark.parametrize(
    "client_name", ["", "   ", "x" * 101, "Pixel\x009", "Pixel\n9", "Pixel\x7f9", None]
)
def test_a_client_name_that_cannot_be_kept_is_refused_before_any_work(
    api: TestClient, cloned_database: ClonedDatabase, client_name: str | None
) -> None:
    body = {"email": new_address(), "password": PASSPHRASE}

    response = api.post(
        BEARER_SIGN_IN,
        json=body if client_name is None else {**body, "client_name": client_name},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"
    assert [error["location"] for error in response.json()["errors"]] == [["body", "client_name"]]
    assert owner_query(cloned_database, "SELECT key FROM rate_limit_counters") == []


@pytest.mark.req("MOB-R28")
def test_the_longest_client_name_is_kept_whole(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    create_account(cloned_database, address)
    longest = "é" * 100

    assert bearer_sign_in(api, address, client_name=longest).status_code == 200

    assert stored_sessions(cloned_database) == [("bearer", longest)]
