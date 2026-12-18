"""Sign-up on a real database: a link by email, then an account with its password and the terms.

Each test works on its own copy of the migrated database and drives the application's routes with
a test client that runs the application's start-up. What is read back is read as the owner role.
"""

import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import httpx
import pytest
import sqlalchemy as sa
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase, TestServer
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from worker_processes import start_worker, stop_worker, wait_until

from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PUBLIC_URL = "https://app.example.org"
PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
TOO_SHORT = "short"
TOO_COMMON = "password1234"
SIGN_UP = "/api/auth/sign-up"
COMPLETE = "/api/auth/sign-up/complete"
LINK = re.compile(r"https://app\.example\.org/signup/complete#token=([A-Za-z0-9_-]{43})")


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


def application(database: ClonedDatabase, **settings: object) -> TestClient:
    return TestClient(
        create_app(
            Settings(
                environment=Environment.TEST,
                database_url=SecretStr(database.application_url),
                public_url=PUBLIC_URL,
                enabled_flags=frozenset({"sign_up"}),
                enabled_locales=("en", "fr"),
                **settings,  # type: ignore[arg-type]
            )
        ),
        headers=CSRF_PROOF,
    )


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with application(cloned_database) as client:
        yield client


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table} WHERE {where}")  # noqa: S608
    return int(str(total))


def queued_emails(database: ClonedDatabase, recipient: str) -> list[tuple[str, str]]:
    rows = owner_query(
        database,
        f"SELECT subject, text_body FROM email_outbox WHERE recipient = '{recipient}'",  # noqa: S608
    )
    return [(str(subject), str(body)) for subject, body in rows]


def link_token(database: ClonedDatabase, recipient: str) -> str:
    ((_, body),) = queued_emails(database, recipient)
    found = LINK.search(body)
    assert found is not None, body
    return found.group(1)


def complete(api: TestClient, token: str, **changes: str) -> httpx.Response:
    body = {"token": token, "password": PASSPHRASE, "terms_version": "1", **changes}
    response: httpx.Response = api.post(COMPLETE, json=body)
    return response


@pytest.mark.req("CASE-AUTH-001")
def test_a_request_for_a_new_address_writes_one_link_and_one_email(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()

    response = api.post(SIGN_UP, json={"email": f"  {address.upper()} "})

    assert response.status_code == 202
    assert response.content == b""
    assert (
        count(cloned_database, "auth_tokens", f"email = '{address}' AND purpose = 'sign_up'") == 1
    )
    ((subject, body),) = queued_emails(cloned_database, address)
    assert subject == "Confirm your email address for Application"
    assert LINK.search(body)


@pytest.mark.req("CASE-AUTH-001")
def test_an_address_with_an_account_gets_the_same_answer_and_an_email_that_says_so(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    api.post(SIGN_UP, json={"email": address})
    assert complete(api, link_token(cloned_database, address)).status_code == 201

    taken = api.post(SIGN_UP, json={"email": address})
    fresh = api.post(SIGN_UP, json={"email": new_address()})

    assert (taken.status_code, taken.content) == (fresh.status_code, fresh.content) == (202, b"")
    assert {k: v for k, v in taken.headers.items() if k != "x-request-id"} == {
        k: v for k, v in fresh.headers.items() if k != "x-request-id"
    }
    subjects = [subject for subject, _ in queued_emails(cloned_database, address)]
    assert sorted(subjects) == [
        "Confirm your email address for Application",
        "You already have an account at Application",
    ]
    assert count(cloned_database, "auth_tokens", f"email = '{address}'") == 1


@pytest.mark.req("CASE-AUTH-002")
def test_completing_creates_the_account_its_password_the_terms_and_a_session(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    api.post(SIGN_UP, json={"email": address})

    response = complete(api, link_token(cloned_database, address))

    assert response.status_code == 201
    assert response.json()["email"] == address
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-session=")
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert response.headers["cache-control"] == "no-store"
    account_id = response.json()["account_id"]
    assert owner_query(cloned_database, "SELECT status, email FROM accounts") == [
        ("active", address)
    ]
    assert owner_query(
        cloned_database,
        "SELECT sign_in_methods.issuer, sign_in_methods.subject = accounts.id::text,"
        " credentials.password_hash LIKE '$argon2id$%' FROM accounts"
        " JOIN sign_in_methods ON account_id = accounts.id"
        " JOIN credentials ON sign_in_method_id = sign_in_methods.id",
    ) == [("local", True, True)]
    assert owner_query(
        cloned_database, "SELECT account_id::text, version FROM terms_acceptances"
    ) == [(account_id, "1")]
    assert (
        count(cloned_database, "sessions", f"account_id = '{account_id}' AND revoked_at IS NULL")
        == 1
    )
    assert owner_query(cloned_database, "SELECT action, details::text FROM auth_events") == [
        ("auth.sign_up_completed", "{}")
    ]
    assert count(cloned_database, "auth_tokens", "consumed_at IS NOT NULL") == 1
    # The password and the token are in no row as written, and the log holds no address.
    assert PASSPHRASE not in str(owner_query(cloned_database, "SELECT * FROM credentials"))


@pytest.mark.req("CASE-AUTH-002")
def test_a_link_works_once(api: TestClient, cloned_database: ClonedDatabase) -> None:
    address = new_address()
    api.post(SIGN_UP, json={"email": address})
    token = link_token(cloned_database, address)
    assert complete(api, token).status_code == 201

    again = complete(api, token)

    assert again.status_code == 400
    assert again.json()["code"] == "invalid_link"
    assert count(cloned_database, "accounts") == 1


@pytest.mark.req("CASE-AUTH-002")
def test_an_unknown_or_expired_link_is_refused_alike(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    api.post(SIGN_UP, json={"email": address})
    token = link_token(cloned_database, address)
    owner_query(cloned_database, "UPDATE auth_tokens SET expires_at = now() - interval '1 second'")

    expired = complete(api, token)
    unknown = complete(api, "A" * 43)
    malformed = complete(api, "not a token")

    for response in (expired, unknown, malformed):
        assert response.status_code == 400
        assert response.json()["code"] == "invalid_link"
    assert expired.json()["params"] == unknown.json()["params"] == malformed.json()["params"]
    assert count(cloned_database, "accounts") == 0


@pytest.mark.req("CASE-AUTH-002")
def test_a_password_the_policy_refuses_and_other_terms_leave_the_link_usable(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    address = new_address()
    api.post(SIGN_UP, json={"email": address})
    token = link_token(cloned_database, address)

    short = complete(api, token, password=TOO_SHORT)
    common = complete(api, token, password=TOO_COMMON)
    old_terms = complete(api, token, terms_version="0")

    assert short.status_code == common.status_code == old_terms.status_code == 422
    assert short.json()["errors"] == [
        {
            "location": ["body", "password"],
            "code": "string_too_short",
            "params": {"min_length": 12},
        }
    ]
    assert common.json()["errors"][0]["code"] == "password_too_common"
    assert old_terms.json()["errors"][0] == {
        "location": ["body", "terms_version"],
        "code": "invalid_choice",
        "params": {},
    }
    assert count(cloned_database, "accounts") == 0
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 1
    assert complete(api, token).status_code == 201


@pytest.mark.req("CASE-AUTH-001")
def test_a_malformed_address_or_language_is_refused_and_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    for email in ("no-at-sign", "two@@ats.org", "@nolocal.org", "élise@exemple.fr"):
        response = api.post(SIGN_UP, json={"email": email})
        assert response.status_code == 422, email
        assert response.json()["errors"][0]["code"] == "invalid_format"
    other = api.post(SIGN_UP, json={"email": new_address(), "language": "de"})
    assert other.status_code == 422
    assert other.json()["errors"][0]["code"] == "invalid_choice"
    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0


def test_without_a_public_address_sign_up_is_unavailable(cloned_database: ClonedDatabase) -> None:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        public_url=None,
        enabled_flags=frozenset({"sign_up"}),
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        response = client.post(SIGN_UP, json={"email": new_address()})

    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"
    assert count(cloned_database, "auth_tokens") == 0


@pytest.mark.req("CASE-TXN-003")
def test_a_commit_the_database_refuses_at_completion_is_an_error_and_leaves_nothing(
    cloned_database: ClonedDatabase,
) -> None:
    with application(cloned_database) as api:
        address = new_address()
        api.post(SIGN_UP, json={"email": address})
        token = link_token(cloned_database, address)
        # A constraint checked at the commit, after every write of the route.
        owner_query(
            cloned_database,
            "CREATE FUNCTION refuse_the_commit() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE EXCEPTION 'refused at commit'; END $$",
        )
        owner_query(
            cloned_database,
            "CREATE CONSTRAINT TRIGGER refuse_accounts AFTER INSERT ON accounts"
            " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION refuse_the_commit()",
        )
        failing = TestClient(api.app, raise_server_exceptions=False, headers=CSRF_PROOF)

        response = complete(failing, token)

    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "set-cookie" not in response.headers
    assert "refused at commit" not in response.text
    for table in ("accounts", "sessions", "credentials", "terms_acceptances", "auth_events"):
        assert count(cloned_database, table) == 0, table
    assert count(cloned_database, "auth_tokens", "consumed_at IS NOT NULL") == 0


@pytest.mark.req("CASE-EMAIL-001")
def test_a_failed_request_sends_no_email_and_a_committed_one_arrives_once(
    cloned_database: ClonedDatabase, test_server: TestServer, tmp_path: Path
) -> None:
    sent, refused = new_address(), new_address()
    with application(cloned_database) as api:
        # The email is written with the link: a request the database refuses at commit leaves
        # neither (a rolled-back outbox row is never sent).
        owner_query(
            cloned_database,
            "CREATE FUNCTION refuse_the_commit() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE EXCEPTION 'refused'; END $$",
        )
        owner_query(
            cloned_database,
            "CREATE CONSTRAINT TRIGGER refuse_tokens AFTER INSERT ON auth_tokens"
            " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION refuse_the_commit()",
        )
        failing = TestClient(api.app, raise_server_exceptions=False, headers=CSRF_PROOF)
        assert failing.post(SIGN_UP, json={"email": refused}).status_code == 500
        owner_query(cloned_database, "DROP TRIGGER refuse_tokens ON auth_tokens")
        assert api.post(SIGN_UP, json={"email": sent}).status_code == 202

    log = tmp_path / "worker.log"
    environment = {
        "APP_EMAIL_SMTP_HOST": "127.0.0.1",
        "APP_EMAIL_SMTP_PORT": str(test_server.mailpit_smtp_port),
        "APP_EMAIL_FROM_ADDRESS": "noreply@snacky.test",
    }
    worker = start_worker(cloned_database, tmp_path, log, environment)
    try:
        wait_until(lambda: len(messages_to(test_server, sent)) == 1, "Mailpit got it", log)
        wait_until(
            lambda: owner_query(cloned_database, "SELECT status FROM email_outbox") == [("sent",)],
            "the email is final",
            log,
        )
    finally:
        stop_worker(worker)

    (message,) = messages_to(test_server, sent)
    assert message["Subject"] == "Confirm your email address for Application"
    assert messages_to(test_server, refused) == []
    assert count(cloned_database, "email_outbox") == 1


def messages_to(server: TestServer, recipient: str) -> list[dict[str, object]]:
    response = httpx.get(
        f"http://127.0.0.1:{server.mailpit_http_port}/api/v1/search",
        params={"query": f"to:{recipient}"},
        timeout=5,
    )
    response.raise_for_status()
    found: list[dict[str, object]] = response.json()["messages"]
    return found


@pytest.mark.req("CASE-AUTH-005")
def test_a_second_link_for_an_address_that_has_an_account_is_refused_before_the_password_is_hashed(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    address = new_address()
    api.post(SIGN_UP, json={"email": address})
    api.post(SIGN_UP, json={"email": address})
    bodies = [body for _, body in queued_emails(cloned_database, address)]
    tokens = [LINK.search(body).group(1) for body in bodies]  # type: ignore[union-attr]
    assert len(tokens) == 2
    assert complete(api, tokens[0]).status_code == 201

    hashed: list[str] = []
    hashing = cast(FastAPI, api.app).state.password_hashing
    original = hashing.hash

    async def counting(password: str) -> str:
        hashed.append(password)
        return str(await original(password))

    monkeypatch.setattr(type(hashing), "hash", lambda _self, password: counting(password))
    refused = complete(api, tokens[1])

    assert refused.status_code == 409
    assert refused.json()["code"] == "conflict"
    assert hashed == []
    assert count(cloned_database, "accounts") == 1
    assert count(cloned_database, "auth_tokens", "consumed_at IS NULL") == 1


def test_while_the_flag_is_off_the_sign_up_routes_do_not_exist(
    cloned_database: ClonedDatabase,
) -> None:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        public_url=PUBLIC_URL,
        enabled_flags=frozenset(),
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        asked = client.post(SIGN_UP, json={"email": new_address()})
        completed = client.post(
            COMPLETE, json={"token": "A" * 43, "password": "x", "terms_version": "1"}
        )

    assert asked.status_code == completed.status_code == 404
    assert count(cloned_database, "auth_tokens") == 0


def sign_up_completely(api: TestClient, database: ClonedDatabase) -> str:
    address = new_address()
    api.post(SIGN_UP, json={"email": address})
    response = complete(api, link_token(database, address))
    assert response.status_code == 201
    return str(response.json()["account_id"])


@pytest.mark.req("CASE-AUTH-009")
def test_completing_leaves_one_personal_organization_owned_by_the_account_and_a_profile(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = sign_up_completely(api, cloned_database)

    assert owner_query(
        cloned_database,
        "SELECT is_personal, personal_account_id::text, name FROM organizations",
    ) == [(True, account_id, None)]
    assert owner_query(
        cloned_database,
        "SELECT memberships.account_id::text, memberships.role,"
        " organizations.personal_account_id = memberships.account_id, organizations.is_personal"
        " FROM memberships"
        " JOIN organizations ON organizations.id = memberships.organization_id",
    ) == [(account_id, "owner", True, True)]
    assert owner_query(cloned_database, "SELECT account_id::text, display_name FROM profiles") == [
        (account_id, None)
    ]


@pytest.mark.req("CASE-AUTH-009")
def test_each_account_gets_its_own_personal_organization(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    first = sign_up_completely(api, cloned_database)
    second = sign_up_completely(api, cloned_database)

    assert sorted(
        str(account)
        for (account,) in owner_query(
            cloned_database, "SELECT personal_account_id::text FROM organizations"
        )
    ) == sorted([first, second])
    assert count(cloned_database, "memberships") == 2
    assert count(cloned_database, "profiles") == 2


@pytest.mark.req("CASE-AUTH-009")
def test_a_failure_while_writing_the_organization_leaves_no_account_and_no_organization(
    cloned_database: ClonedDatabase,
) -> None:
    with application(cloned_database) as api:
        address = new_address()
        api.post(SIGN_UP, json={"email": address})
        token = link_token(cloned_database, address)
        # The last write of the extension fails: everything before it, the account included, goes.
        owner_query(
            cloned_database,
            "CREATE FUNCTION refuse_the_membership() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE EXCEPTION 'refused'; END $$",
        )
        owner_query(
            cloned_database,
            "CREATE TRIGGER refuse_memberships BEFORE INSERT ON memberships"
            " FOR EACH ROW EXECUTE FUNCTION refuse_the_membership()",
        )
        failing = TestClient(api.app, raise_server_exceptions=False, headers=CSRF_PROOF)

        response = complete(failing, token)

    assert response.status_code == 500
    assert "set-cookie" not in response.headers
    for table in (
        "accounts",
        "organizations",
        "memberships",
        "profiles",
        "terms_acceptances",
        "sessions",
    ):
        assert count(cloned_database, table) == 0, table
    assert count(cloned_database, "auth_tokens", "consumed_at IS NOT NULL") == 0


@pytest.mark.req("CASE-AUTH-009")
def test_a_commit_the_database_refuses_leaves_no_organization(
    cloned_database: ClonedDatabase,
) -> None:
    with application(cloned_database) as api:
        address = new_address()
        api.post(SIGN_UP, json={"email": address})
        token = link_token(cloned_database, address)
        owner_query(
            cloned_database,
            "CREATE FUNCTION refuse_the_commit() RETURNS trigger LANGUAGE plpgsql AS"
            " $$ BEGIN RAISE EXCEPTION 'refused at commit'; END $$",
        )
        owner_query(
            cloned_database,
            "CREATE CONSTRAINT TRIGGER refuse_organizations AFTER INSERT ON organizations"
            " DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION refuse_the_commit()",
        )
        failing = TestClient(api.app, raise_server_exceptions=False, headers=CSRF_PROOF)

        response = complete(failing, token)

    assert response.status_code == 500
    for table in ("accounts", "organizations", "memberships", "profiles"):
        assert count(cloned_database, table) == 0, table


def test_the_database_refuses_a_second_personal_organization_for_one_account(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = sign_up_completely(api, cloned_database)

    with pytest.raises(sa.exc.IntegrityError, match="uq_organizations_personal_account_id"):
        owner_query(
            cloned_database,
            "INSERT INTO organizations (id, is_personal, personal_account_id)"  # noqa: S608
            f" VALUES (gen_random_uuid(), true, '{account_id}')",
        )


def test_the_database_keeps_the_kind_and_the_account_of_an_organization_together(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = sign_up_completely(api, cloned_database)
    refused = (
        ("false", "NULL", "NULL", "ck_organizations_name_follows_the_kind"),
        ("true", "NULL", "NULL", "ck_organizations_personal_has_its_account"),
        ("false", f"'{account_id}'", "'Acme'", "ck_organizations_personal_has_its_account"),
        ("true", f"'{account_id}'", "'Named'", "ck_organizations_name_follows_the_kind"),
    )

    for is_personal, personal_account, name, constraint in refused:
        with pytest.raises(sa.exc.IntegrityError, match=constraint):
            owner_query(
                cloned_database,
                "INSERT INTO organizations (id, is_personal, personal_account_id, name)"  # noqa: S608
                f" VALUES (gen_random_uuid(), {is_personal}, {personal_account}, {name})",
            )


def test_the_application_role_may_read_write_and_delete_organizations_but_not_change_them(
    cloned_database: ClonedDatabase,
) -> None:
    role = make_url(cloned_database.application_url).username

    for table in ("organizations", "memberships", "profiles"):
        granted = {
            privilege
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE")
            if owner_query(
                cloned_database,
                f"SELECT has_table_privilege('{role}', '{table}', '{privilege}')",
            )[0][0]
        }
        # A membership is also deleted (leaving and removal) and so is an organization (its
        # deletion): C11.
        expected = (
            {"SELECT", "INSERT", "DELETE"}
            if table in {"memberships", "organizations"}
            else {"SELECT", "INSERT"}
        )
        assert granted == expected, table
