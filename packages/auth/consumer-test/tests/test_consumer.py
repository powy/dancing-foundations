"""ADR-0073's scenarios: the built package, installed alone, runs in an application that is not
the foundation's backend."""

import datetime as dt
import importlib.metadata
import json
import os
import secrets
import sys
import uuid
from pathlib import Path

import foundation_auth
import psycopg
import pytest
from alembic.script import ScriptDirectory
from conftest import Database, Running, Server, migrate, migration_config
from consumer_app.app import MINIMUM_PASSWORD_LENGTH
from consumer_app.extension import ExtensionFailedError
from foundation_auth.second_factor import (
    TotpCodeAccepted,
    TotpEncryptionKey,
    check_totp_code,
    decrypt_totp_secret,
    encrypt_totp_secret,
)

PASSWORD = secrets.token_urlsafe(18)
NEW_PASSWORD = secrets.token_urlsafe(18)
REPOSITORY_SOURCES = Path(__file__).resolve().parents[2] / "src"


def _fresh_address() -> str:
    return f"person-{uuid.uuid7().hex[-12:]}@example.test"


def _token(owner: psycopg.Connection[tuple[object, ...]], kind: str, address: str) -> str:
    row = owner.execute(
        "SELECT token FROM outbox WHERE kind = %s AND recipient = %s ORDER BY id DESC LIMIT 1",
        (kind, address),
    ).fetchone()
    assert row is not None
    token = row[0]
    assert isinstance(token, str)
    return token


def _count(owner: psycopg.Connection[tuple[object, ...]], query: str, *parameters: object) -> int:
    row = owner.execute(query, parameters).fetchone()
    assert row is not None
    count = row[0]
    assert isinstance(count, int)
    return count


async def _sign_up(
    running: Running, owner: psycopg.Connection[tuple[object, ...]], address: str, organization: str
) -> None:
    asked = await running.client.post("/auth/sign-up", json={"email": address})
    assert asked.status_code == 202
    completed = await running.client.post(
        "/auth/sign-up/complete",
        json={
            "token": _token(owner, "SignUpLinkEmail", address),
            "password": PASSWORD,
            "organization_name": organization,
        },
    )
    assert completed.status_code == 201


def test_the_package_comes_from_the_installed_wheel() -> None:
    package = Path(foundation_auth.__file__).resolve()
    assert "site-packages" in package.parts
    assert not package.is_relative_to(REPOSITORY_SOURCES)
    assert not any(
        Path(entry).resolve().is_relative_to(REPOSITORY_SOURCES) for entry in sys.path if entry
    )
    assert "PYTHONPATH" not in os.environ  # noqa: TID251 - the isolation is checked here
    # The migrations are files of the installed package, found as a resource.
    assert foundation_auth.MIGRATIONS_LOCATION == "foundation_auth:migrations/versions"
    assert (package.parent / "migrations" / "versions").is_dir()
    # It was installed from a file, the wheel `run.py` built, not resolved from an index.
    direct_url = importlib.metadata.distribution("foundation-auth").read_text("direct_url.json")
    assert direct_url is not None
    assert json.loads(direct_url)["url"].endswith(".whl")


def test_both_series_are_applied(owner: psycopg.Connection[tuple[object, ...]]) -> None:
    tables = {
        row[0]
        for row in owner.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
    }
    assert foundation_auth.TABLE_NAMES <= tables
    assert {"organizations", "outbox", "alembic_version"} <= tables
    heads = {row[0] for row in owner.execute("SELECT version_num FROM alembic_version")}
    # The head of each series: the consumer's, and the package's as the installed package has it.
    expected = set(ScriptDirectory.from_config(migration_config()).get_heads())
    assert heads == expected
    assert "5a2d9c4e7b10" in heads


def _schema(owner: psycopg.Connection[tuple[object, ...]]) -> list[tuple[object, ...]]:
    return (
        owner.execute(
            "SELECT table_name, column_name, data_type FROM information_schema.columns"
            " WHERE table_schema = 'public' ORDER BY 1, 2"
        ).fetchall()
        + owner.execute("SELECT version_num FROM alembic_version ORDER BY 1").fetchall()
    )


def test_migrating_again_changes_nothing(
    database: Database, server: Server, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    before = _schema(owner)
    migrate(database, server.application[0])
    assert _schema(owner) == before


@pytest.mark.anyio
async def test_sign_up_stores_the_extra_field_in_the_personal_organization(
    running: Running, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    address = _fresh_address()
    await _sign_up(running, owner, address, "Ada's workshop")
    me = await running.client.get("/me")
    assert me.status_code == 200
    assert me.json() == {"email": address, "organization": "Ada's workshop"}
    row = owner.execute(
        "SELECT o.name FROM organizations o JOIN accounts a ON a.id = o.account_id"
        " WHERE a.email = %s",
        (address,),
    ).fetchone()
    assert row == ("Ada's workshop",)
    assert (
        _count(
            owner, "SELECT count(*) FROM outbox WHERE kind = 'Welcome' AND recipient = %s", address
        )
        == 1
    )


@pytest.mark.anyio
async def test_the_organization_references_its_account(
    owner: psycopg.Connection[tuple[object, ...]], running: Running
) -> None:
    del running
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        owner.execute(
            "INSERT INTO organizations (id, account_id, name) VALUES (%s, %s, 'orphan')",
            (uuid.uuid7(), uuid.uuid7()),
        )


@pytest.mark.anyio
async def test_a_failing_extension_leaves_no_account_organization_or_email(
    failing: Running, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    address = _fresh_address()
    await failing.client.post("/auth/sign-up", json={"email": address})
    token = _token(owner, "SignUpLinkEmail", address)
    # The client re-raises what the route raised: it is the extension's own failure, after its
    # writes, that ends the request.
    with pytest.raises(ExtensionFailedError):
        await failing.client.post(
            "/auth/sign-up/complete",
            json={"token": token, "password": PASSWORD, "organization_name": "Doomed"},
        )
    assert _count(owner, "SELECT count(*) FROM accounts WHERE email = %s", address) == 0
    assert _count(owner, "SELECT count(*) FROM organizations WHERE name = 'Doomed'") == 0
    assert (
        _count(
            owner, "SELECT count(*) FROM outbox WHERE kind = 'Welcome' AND recipient = %s", address
        )
        == 0
    )
    # The link is not consumed: the same person can try again.
    assert (
        _count(
            owner,
            "SELECT count(*) FROM auth_tokens WHERE email = %s AND consumed_at IS NULL",
            address,
        )
        == 1
    )


@pytest.mark.anyio
async def test_sign_in_and_sign_out(
    running: Running, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    address = _fresh_address()
    await _sign_up(running, owner, address, "Sign-in house")
    token = running.client.cookies.get("session")
    assert token is not None
    await running.client.post("/auth/sign-out")
    running.client.cookies.set("session", token)  # the browser forgot it; the server must too
    assert (await running.client.get("/me")).status_code == 401
    running.client.cookies.clear()

    wrong = await running.client.post(
        "/auth/sign-in", json={"email": address, "password": secrets.token_urlsafe(18)}
    )
    unknown = await running.client.post(
        "/auth/sign-in", json={"email": _fresh_address(), "password": PASSWORD}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()

    right = await running.client.post(
        "/auth/sign-in", json={"email": address, "password": PASSWORD}
    )
    assert right.status_code == 200
    assert (await running.client.get("/me")).json()["email"] == address
    token = running.client.cookies.get("session")
    assert token is not None
    assert (await running.client.post("/auth/sign-out")).status_code == 204
    running.client.cookies.set("session", token)
    assert (await running.client.get("/me")).status_code == 401
    running.client.cookies.clear()


@pytest.mark.anyio
async def test_password_reset_replaces_the_password_and_ends_the_sessions(
    running: Running, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    address = _fresh_address()
    await _sign_up(running, owner, address, "Reset house")
    assert (await running.client.get("/me")).status_code == 200

    assert (
        await running.client.post("/auth/password-reset", json={"email": address})
    ).status_code == 202
    done = await running.client.post(
        "/auth/password-reset/complete",
        json={"token": _token(owner, "PasswordResetLinkEmail", address), "password": NEW_PASSWORD},
    )
    assert done.status_code == 204
    assert (await running.client.get("/me")).status_code == 401
    assert (
        _count(
            owner,
            "SELECT count(*) FROM outbox WHERE kind = 'PasswordChangedEmail' AND recipient = %s",
            address,
        )
        == 1
    )

    old = await running.client.post("/auth/sign-in", json={"email": address, "password": PASSWORD})
    assert old.status_code == 401
    new = await running.client.post(
        "/auth/sign-in", json={"email": address, "password": NEW_PASSWORD}
    )
    assert new.status_code == 200
    # The business reference survives the reset.
    assert (await running.client.get("/me")).json()["organization"] == "Reset house"


@pytest.mark.anyio
async def test_an_address_with_an_account_gets_a_notice_and_no_link(
    running: Running, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    address = _fresh_address()
    await _sign_up(running, owner, address, "Twice house")
    assert (await running.client.post("/auth/sign-up", json={"email": address})).status_code == 202
    assert (
        _count(
            owner,
            "SELECT count(*) FROM outbox WHERE kind = 'AccountExistsEmail' AND recipient = %s",
            address,
        )
        == 1
    )
    assert _count(owner, "SELECT count(*) FROM auth_tokens WHERE email = %s", address) == 1


@pytest.mark.anyio
async def test_a_short_password_is_refused_before_anything_is_written(
    running: Running, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    address = _fresh_address()
    await running.client.post("/auth/sign-up", json={"email": address})
    answer = await running.client.post(
        "/auth/sign-up/complete",
        json={
            "token": _token(owner, "SignUpLinkEmail", address),
            "password": "x" * (MINIMUM_PASSWORD_LENGTH - 1),
            "organization_name": "Short",
        },
    )
    assert answer.status_code == 422
    assert _count(owner, "SELECT count(*) FROM accounts WHERE email = %s", address) == 0


@pytest.mark.anyio
async def test_sign_in_is_limited_by_the_consumers_own_store(
    running: Running, owner: psycopg.Connection[tuple[object, ...]]
) -> None:
    address = _fresh_address()
    await _sign_up(running, owner, address, "Limited house")
    await running.client.post("/auth/sign-out")
    body = {"email": address, "password": secrets.token_urlsafe(18)}
    # The policy allows four attempts for one address in the window, the fifth is refused.
    answers = [
        (await running.client.post("/auth/sign-in", json=body)).status_code for _ in range(5)
    ]
    assert answers == [401, 401, 401, 401, 429]
    right = await running.client.post(
        "/auth/sign-in", json={"email": address, "password": PASSWORD}
    )
    assert right.status_code == 429


def test_the_second_factor_functions_work_from_the_installed_package() -> None:
    key, factor_id = TotpEncryptionKey(secrets.token_bytes(32)), uuid.uuid7()
    # The secret of RFC 6238's test vectors, whose code is 287082 at 59 seconds.
    stored = encrypt_totp_secret(key, factor_id, b"12345678901234567890")
    secret = decrypt_totp_secret([key], factor_id, stored)

    at_59_seconds = dt.datetime(1970, 1, 1, 0, 0, 59, tzinfo=dt.UTC)
    assert check_totp_code(secret, "287082", at_59_seconds, None) == TotpCodeAccepted(1)
