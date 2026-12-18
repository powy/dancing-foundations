"""The seed command on a real database (C10, CTR-R21).

Each test works on its own copy of the migrated database. The command runs as the application
role, like in development, and what it wrote is read back as the owner role.
"""

import asyncio
import datetime as dt
import json
import os
import subprocess
import sys

import pytest
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from foundation_auth.passwords import PasswordCheck, PasswordHashParameters, check_password

from app.core.config import Environment, Settings
from app.seed import DEMO_ADDRESS, DEMO_ITEMS, DEMO_PASSWORD, SeedResult, seed

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.UTC)


def run_seed(database: ClonedDatabase) -> SeedResult:
    settings = Settings(environment=Environment.TEST, argon2_memory_kib=64, argon2_time_cost=1)

    async def run() -> SeedResult:
        engine = engine_for(database)
        try:
            return (await seed(engine, settings, NOW)).result
        finally:
            await engine.dispose()

    return asyncio.run(run())


def counts(database: ClonedDatabase) -> list[object]:
    statement = (
        "SELECT (SELECT count(*) FROM accounts), (SELECT count(*) FROM profiles),"
        " (SELECT count(*) FROM organizations WHERE is_personal),"
        " (SELECT count(*) FROM memberships), (SELECT count(*) FROM items),"
        " (SELECT count(*) FROM terms_acceptances), (SELECT count(*) FROM credentials)"
    )
    return list(owner_query(database, statement)[0])


@pytest.mark.req("CTR-R21")
def test_the_seed_leaves_an_account_its_personal_organization_and_the_items(
    cloned_database: ClonedDatabase,
) -> None:
    assert run_seed(cloned_database) is SeedResult.CREATED

    assert counts(cloned_database) == [1, 1, 1, 1, len(DEMO_ITEMS), 1, 1]
    rows = owner_query(
        cloned_database,
        "SELECT i.title FROM items i JOIN organizations o ON o.id = i.organization_id"
        " WHERE o.is_personal ORDER BY i.created_at",
    )
    assert [row[0] for row in rows] == [title for title, _ in DEMO_ITEMS]


@pytest.mark.req("CTR-R21")
def test_the_demo_password_opens_the_demo_account(cloned_database: ClonedDatabase) -> None:
    run_seed(cloned_database)

    statement = (
        "SELECT c.password_hash FROM credentials c JOIN sign_in_methods m"
        " ON m.id = c.sign_in_method_id JOIN accounts a ON a.id = m.account_id"
        " WHERE a.email = 'demo@example.org'"
    )
    assert DEMO_ADDRESS == "demo@example.org"
    stored = owner_query(cloned_database, statement)
    assert isinstance(stored[0][0], str)
    assert isinstance(check_password(CHEAP, DEMO_PASSWORD, stored[0][0]), PasswordCheck)


@pytest.mark.req("CTR-R21")
def test_running_the_seed_again_changes_nothing(cloned_database: ClonedDatabase) -> None:
    run_seed(cloned_database)
    before = counts(cloned_database)
    ids_before = owner_query(cloned_database, "SELECT id FROM items ORDER BY id")

    assert run_seed(cloned_database) is SeedResult.ALREADY_THERE

    assert counts(cloned_database) == before
    assert owner_query(cloned_database, "SELECT id FROM items ORDER BY id") == ids_before


@pytest.mark.req("CTR-R21")
def test_the_command_prints_its_json_and_exits_0_twice(cloned_database: ClonedDatabase) -> None:
    env = {
        **os.environ,  # noqa: TID251 - the child process needs the whole environment, plus settings
        "APP_ENVIRONMENT": "test",
        "APP_DATABASE_URL": cloned_database.application_url,
        "APP_ARGON2_MEMORY_KIB": "64",
        "APP_ARGON2_TIME_COST": "1",
    }
    results = []
    for _ in range(2):
        completed = subprocess.run(  # noqa: S603 - this interpreter and a fixed module
            [sys.executable, "-m", "app.seed", "--json"],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
            env=env,
        )
        assert completed.returncode == 0, completed.stderr
        results.append(json.loads(completed.stdout))

    assert [document["result"] for document in results] == ["created", "already_there"]
    assert results[0]["email"] == DEMO_ADDRESS
