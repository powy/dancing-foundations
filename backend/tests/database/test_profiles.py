"""The statement that changes a display name, on a real database (ADR-0067, ADR-0072).

What the routes answer is proved from outside, by `CONF-CONC-002` to `CONF-CONC-005`.
"""

import asyncio
import datetime as dt
import uuid

import pytest
import sqlalchemy as sa
from database_access import business_session, owner_query
from database_server import ClonedDatabase

from app.platform.accounts.profiles import (
    ProfileChanged,
    ProfileVersionChanged,
    StoredProfile,
    change_display_name,
)

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

CREATED = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
CHANGED = dt.datetime(2026, 2, 3, 4, 5, 6, tzinfo=dt.UTC)


def create_profile_row(database: ClonedDatabase) -> uuid.UUID:
    account_id = uuid.uuid4()  # noqa: TID251 - a test's own identifier
    owner_query(
        database,
        f"INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{account_id}@example.org', now())",
    )
    owner_query(
        database,
        f"INSERT INTO profiles (account_id, created_at, updated_at) VALUES"  # noqa: S608
        f" ('{account_id}', '{CREATED.isoformat()}', '{CREATED.isoformat()}')",
    )
    return account_id


def change(
    database: ClonedDatabase, account_id: uuid.UUID, name: str | None, from_version: int
) -> ProfileChanged | ProfileVersionChanged:
    async def write() -> ProfileChanged | ProfileVersionChanged:
        async with business_session(database) as session:
            outcome = await change_display_name(session, account_id, name, from_version, CHANGED)
            await session.commit()
            return outcome

    return asyncio.run(write())


def stored(database: ClonedDatabase, account_id: uuid.UUID) -> tuple[object, ...]:
    (row,) = owner_query(
        database,
        "SELECT display_name, version, updated_at FROM profiles"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )
    return row


@pytest.mark.req("CASE-CONC-004")
def test_a_change_from_the_stored_version_writes_the_name_the_next_version_and_the_time(
    cloned_database: ClonedDatabase,
) -> None:
    mine = create_profile_row(cloned_database)
    other = create_profile_row(cloned_database)

    assert change(cloned_database, mine, "Ada", 1) == ProfileChanged(StoredProfile("Ada", 2))
    assert stored(cloned_database, mine) == ("Ada", 2, CHANGED)
    assert change(cloned_database, mine, None, 2) == ProfileChanged(StoredProfile(None, 3))

    assert stored(cloned_database, mine) == (None, 3, CHANGED)
    assert stored(cloned_database, other) == (None, 1, CREATED)


@pytest.mark.req("CASE-CONC-004")
def test_a_change_from_any_other_version_writes_nothing(cloned_database: ClonedDatabase) -> None:
    account_id = create_profile_row(cloned_database)
    change(cloned_database, account_id, "Ada", 1)

    for version in (1, 3):
        assert change(cloned_database, account_id, "Grace", version) == ProfileVersionChanged()

    assert stored(cloned_database, account_id) == ("Ada", 2, CHANGED)


@pytest.mark.req("CASE-CONC-004")
def test_a_change_that_waited_for_another_from_the_same_version_writes_nothing(
    cloned_database: ClonedDatabase,
) -> None:
    account_id = create_profile_row(cloned_database)

    async def write_both() -> tuple[object, object]:
        async with (
            business_session(cloned_database) as first,
            business_session(cloned_database) as second,
        ):
            written = await change_display_name(first, account_id, "Ada", 1, CHANGED)
            waiting = asyncio.create_task(
                change_display_name(second, account_id, "Grace", 1, CHANGED)
            )
            # The row is locked by the first change, not committed: the second cannot answer yet.
            done, _ = await asyncio.wait({waiting}, timeout=0.5)
            assert not done
            await first.commit()
            refused = await waiting
            await second.commit()
            return written, refused

    written, refused = asyncio.run(write_both())

    assert written == ProfileChanged(StoredProfile("Ada", 2))
    assert refused == ProfileVersionChanged()
    assert stored(cloned_database, account_id) == ("Ada", 2, CHANGED)


@pytest.mark.req("CASE-CONC-004")
def test_the_application_role_changes_only_the_columns_a_change_writes(
    cloned_database: ClonedDatabase,
) -> None:
    columns = ("account_id", "display_name", "version", "created_at", "updated_at")

    async def updatable() -> set[str]:
        async with business_session(cloned_database) as session:
            return {
                column
                for column in columns
                if await session.scalar(
                    sa.text("SELECT has_column_privilege(current_user, 'profiles', :c, 'UPDATE')"),
                    {"c": column},
                )
            }

    assert asyncio.run(updatable()) == {"display_name", "version", "updated_at"}
