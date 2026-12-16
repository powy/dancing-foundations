"""Account settings on a real database: stored as one document, changed under optimistic locking.

Each test works on its own copy of the migrated database and drives the application's routes with
a test client that runs the application's start-up. What is read back is read as the owner role.
"""

import asyncio
import json
import threading
import uuid
from collections.abc import Iterator

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import SecretStr

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.main import create_app
from app.platform.accounts.account_settings import (
    SettingsSaved,
    SettingsVersionChanged,
    save_settings,
)

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
SIGN_IN = "/api/auth/sign-in"
SETTINGS = "/api/account/settings"
# Cheap parameters, so the tests need not wait for a full-cost hash.
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
DEFAULTS = {
    "theme": "system",
    "language": None,
    "time_zone": None,
    "product_emails": False,
}


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


def build_api(cloned_database: ClonedDatabase) -> TestClient:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        enabled_locales=("en", "fr"),
    )
    return TestClient(create_app(settings), headers=CSRF_PROOF)


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database) as client:
        yield client


def create_account(database: ClonedDatabase, address: str) -> str:
    account_id = str(uuid.uuid4())  # noqa: TID251 - a test's own identifier
    method_id = str(uuid.uuid4())  # noqa: TID251
    owner_query(
        database,
        f"INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    owner_query(
        database,
        f"INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{method_id}', '{account_id}', 'local', '{account_id}')",
    )
    owner_query(
        database,
        f"INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"  # noqa: S608
        f" ('{method_id}', '{hash_password(CHEAP, PASSPHRASE)}')",
    )
    return account_id


def signed_in(api: TestClient, database: ClonedDatabase) -> str:
    """Create an account, sign it in on `api`, and return the account's identifier."""
    address = new_address()
    account_id = create_account(database, address)
    response = api.post(SIGN_IN, json={"email": address, "password": PASSPHRASE})
    assert response.status_code == 200
    return account_id


def stored(database: ClonedDatabase, account_id: str) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        f"SELECT version, document::text FROM account_settings"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )


def patch(api: TestClient, body: dict[str, object], if_match: str | None = None) -> httpx.Response:
    headers = {} if if_match is None else {"If-Match": if_match}
    response: httpx.Response = api.patch(SETTINGS, json=body, headers=headers)
    return response


@pytest.mark.req("CASE-CONC-001")
def test_an_account_with_nothing_stored_reads_the_defaults_and_a_version(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)

    response = api.get(SETTINGS)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert {key: value for key, value in body.items() if key != "version"} == DEFAULTS
    assert response.headers["etag"] == f'"{body["version"]}"'
    assert stored(cloned_database, account_id) == []


@pytest.mark.req("CASE-CONC-001")
def test_a_change_with_the_version_read_is_stored_and_gives_the_next_version(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)
    first = api.get(SETTINGS)

    response = patch(api, {"theme": "dark"}, first.headers["etag"])

    assert response.status_code == 200
    body = response.json()
    assert body["theme"] == "dark"
    assert body["version"] == first.json()["version"] + 1
    assert response.headers["etag"] == f'"{body["version"]}"'
    assert api.get(SETTINGS).json() == body
    ((version, document),) = stored(cloned_database, account_id)
    assert version == body["version"]
    assert json.loads(str(document)) == {"theme": "dark"}


@pytest.mark.req("CASE-CONC-001")
def test_a_change_names_only_what_it_changes_and_null_clears_an_optional_setting(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)
    tag = api.get(SETTINGS).headers["etag"]
    tag = patch(api, {"theme": "dark", "language": "fr", "time_zone": "Europe/Paris"}, tag).headers[
        "etag"
    ]

    changed = patch(api, {"product_emails": True}, tag)
    assert changed.json() | {"version": 0} == {
        "theme": "dark",
        "language": "fr",
        "time_zone": "Europe/Paris",
        "product_emails": True,
        "version": 0,
    }

    cleared = patch(api, {"language": None}, changed.headers["etag"])
    assert cleared.status_code == 200
    assert cleared.json()["language"] is None
    assert cleared.json()["theme"] == "dark"
    assert cleared.json()["time_zone"] == "Europe/Paris"
    ((_, document),) = stored(cloned_database, account_id)
    assert json.loads(str(document)) == {
        "theme": "dark",
        "time_zone": "Europe/Paris",
        "product_emails": True,
    }


@pytest.mark.req("CASE-CONC-002")
def test_the_second_of_two_changes_from_the_same_version_is_refused_and_loses_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)
    tag = api.get(SETTINGS).headers["etag"]

    first = patch(api, {"theme": "dark"}, tag)
    second = patch(api, {"product_emails": True}, tag)

    assert first.status_code == 200
    assert second.status_code == 412
    assert second.json()["code"] == "precondition_failed"
    assert second.headers["content-type"].startswith("application/problem+json")
    ((version, document),) = stored(cloned_database, account_id)
    assert version == first.json()["version"]
    assert json.loads(str(document)) == {"theme": "dark"}


@pytest.mark.req("CASE-CONC-002")
@pytest.mark.parametrize("rows_before", [0, 1], ids=["no row yet", "a row at version 2"])
def test_two_simultaneous_changes_from_the_same_version_let_exactly_one_through_and_keep_its_own(
    cloned_database: ClonedDatabase, rows_before: int
) -> None:
    with build_api(cloned_database) as api:
        account_id = signed_in(api, cloned_database)
        tag = api.get(SETTINGS).headers["etag"]
        if rows_before:
            tag = patch(api, {"language": "fr"}, tag).headers["etag"]
        token = api.cookies["session"]
        barrier = threading.Barrier(2)
        answers: list[tuple[str, httpx.Response]] = []

        def write(theme: str) -> None:
            # No `with`: the application's start-up ran once, on `api`.
            other = TestClient(api.app, headers=CSRF_PROOF)
            barrier.wait()
            response = other.patch(
                SETTINGS,
                json={"theme": theme},
                headers={"If-Match": tag, "Cookie": f"session={token}"},
            )
            answers.append((theme, response))

        threads = [threading.Thread(target=write, args=(theme,)) for theme in ("dark", "light")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert sorted(response.status_code for _, response in answers) == [200, 412]
    ((winning_theme, winner),) = [(t, r) for t, r in answers if r.status_code == 200]
    ((_, document),) = stored(cloned_database, account_id)
    assert json.loads(str(document))["theme"] == winning_theme
    assert owner_query(
        cloned_database,
        f"SELECT version FROM account_settings WHERE account_id = '{account_id}'",  # noqa: S608
    ) == [(winner.json()["version"],)]


@pytest.mark.req("CASE-CONC-002")
def test_the_write_itself_refuses_a_version_that_is_no_longer_current(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)
    tag = api.get(SETTINGS).headers["etag"]
    assert patch(api, {"theme": "dark"}, tag).status_code == 200  # the row is at version 2

    async def write_from(version: int) -> object:
        async with business_session(cloned_database) as session:
            outcome = await save_settings(
                session, uuid.UUID(account_id), version, {"theme": "light"}, utc_now()
            )
            await session.commit()
            return outcome

    assert isinstance(asyncio.run(write_from(1)), SettingsVersionChanged)
    assert isinstance(asyncio.run(write_from(5)), SettingsVersionChanged)
    ((version, document),) = stored(cloned_database, account_id)
    assert (version, json.loads(str(document))) == (2, {"theme": "dark"})
    assert isinstance(asyncio.run(write_from(2)), SettingsSaved)


@pytest.mark.req("CASE-CONC-002")
def test_a_change_without_if_match_is_refused_before_anything_is_written(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)

    response = patch(api, {"theme": "dark"})

    assert response.status_code == 428
    assert response.json()["code"] == "precondition_required"
    assert stored(cloned_database, account_id) == []


@pytest.mark.req("CASE-CONC-002")
def test_a_weak_tag_is_accepted_and_a_tag_that_is_no_version_is_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in(api, cloned_database)
    tag = api.get(SETTINGS).headers["etag"]

    for wrong in ('"not-a-version"', "*", tag.strip('"'), '"0"', '"99"'):
        assert patch(api, {"theme": "dark"}, wrong).status_code == 412

    assert patch(api, {"theme": "dark"}, f"W/{tag}").status_code == 200


@pytest.mark.req("CASE-CONC-003")
def test_a_setting_the_code_does_not_declare_is_kept_when_another_is_saved(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)
    tag = patch(api, {"theme": "dark"}, api.get(SETTINGS).headers["etag"]).headers["etag"]
    owner_query(
        cloned_database,
        "UPDATE account_settings SET document = document || '{\"from_a_newer_release\": [1, 2]}'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )

    response = patch(api, {"product_emails": True}, tag)

    assert response.status_code == 200
    assert "from_a_newer_release" not in response.json()
    ((_, document),) = stored(cloned_database, account_id)
    assert json.loads(str(document)) == {
        "theme": "dark",
        "from_a_newer_release": [1, 2],
        "product_emails": True,
    }


@pytest.mark.req("CASE-CONC-003")
def test_a_request_that_names_an_unknown_setting_or_a_bad_value_is_refused_and_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in(api, cloned_database)
    tag = api.get(SETTINGS).headers["etag"]
    bad_bodies: list[tuple[dict[str, object], str, str]] = [
        ({"colour": "red"}, "colour", "unknown_field"),
        ({"theme": "purple"}, "theme", "invalid_choice"),
        ({"theme": None}, "theme", "invalid"),
        ({"product_emails": None}, "product_emails", "invalid"),
        ({"language": "de"}, "language", "invalid_choice"),
        ({"language": "not a language"}, "language", "invalid_format"),
        ({"time_zone": "Mars/Olympus"}, "time_zone", "invalid"),
        ({"version": 7}, "version", "unknown_field"),
    ]

    for body, field, code in bad_bodies:
        response = patch(api, body, tag)
        assert response.status_code == 422, body
        assert [(e["location"][-1], e["code"]) for e in response.json()["errors"]] == [
            (field, code)
        ], body

    assert stored(cloned_database, account_id) == []


@pytest.mark.req("CASE-CONC-003")
def test_settings_are_the_account_s_own(api: TestClient, cloned_database: ClonedDatabase) -> None:
    mine = signed_in(api, cloned_database)
    other = create_account(cloned_database, new_address())
    patch(api, {"theme": "dark"}, api.get(SETTINGS).headers["etag"])

    assert stored(cloned_database, other) == []
    assert len(stored(cloned_database, mine)) == 1


@pytest.mark.req("CASE-CONC-003")
def test_a_request_with_no_usable_session_is_refused_and_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    for refused in (
        api.get(SETTINGS),
        patch(api, {"theme": "dark"}, '"1"'),
        patch(api, {"colour": "red"}),
    ):
        assert refused.status_code == 401
        assert refused.json()["code"] == "unauthenticated"
        assert refused.headers["cache-control"] == "no-store"
    assert owner_query(cloned_database, "SELECT count(*) FROM account_settings") == [(0,)]
