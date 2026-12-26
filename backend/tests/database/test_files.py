# ruff: noqa: S608  (the statements are built from identifiers the tests made themselves)
"""The `files` table on a real database: its states, its key and what a published file keeps (ADR-0055, ADR-0058, ADR-0059).

Each test works on its own copy of the migrated database. Rows are written as the owner role to
probe the constraints and the trigger, and through the service as the application role to show
the moves and the rights it really has.
"""

import asyncio
import datetime as dt
import uuid

import pytest
import sqlalchemy as sa
from database_access import business_session, owner_query
from database_server import ClonedDatabase

from app.platform.files.api import (
    ATTACHMENT,
    FileNotInState,
    create_pending,
    mark_deleting,
    mark_ready,
    storage_key_of,
)

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

HASH = "a" * 64
TRIGGER = "keeps its identity|moves forward|does not change"
NOW = dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.UTC)


def add_account(database: ClonedDatabase) -> uuid.UUID:
    identifier = uuid.uuid7()
    owner_query(
        database,
        f"INSERT INTO accounts (id, email, email_verified_at) VALUES ('{identifier}', '{identifier}@example.org', now())",
    )
    return identifier


def add_organization(database: ClonedDatabase) -> uuid.UUID:
    identifier = uuid.uuid7()
    owner_query(
        database,
        f"INSERT INTO organizations (id, is_personal, name) VALUES ('{identifier}', false, 'Org')",
    )
    return identifier


def insert_file(  # noqa: PLR0913 - the columns of one row, each optional
    database: ClonedDatabase,
    organization: uuid.UUID,
    *,
    purpose: str = "attachment",
    account: uuid.UUID | None = None,
    key: str | None = None,
    state: str = "pending",
    columns: str = "",
    values: str = "",
) -> uuid.UUID:
    identifier = uuid.uuid7()
    stored_key = key or storage_key_of(identifier, organization, account)
    owner = "NULL" if account is None else f"'{account}'"
    owner_query(
        database,
        "INSERT INTO files (id, organization_id, purpose, account_id, storage_key, display_name, "
        f"state{columns}) VALUES ('{identifier}', '{organization}', '{purpose}', {owner}, "
        f"'{stored_key}', 'report.pdf', '{state}'{values})",
    )
    return identifier


def ready(database: ClonedDatabase, organization: uuid.UUID) -> uuid.UUID:
    return insert_file(
        database,
        organization,
        state="ready",
        columns=", size_bytes, detected_type, content_hash",
        values=f", 12, 'application/pdf', '{HASH}'",
    )


def rejected(database: ClonedDatabase, statement: str) -> str:
    with pytest.raises(sa.exc.IntegrityError) as raised:
        owner_query(database, statement)
    return str(raised.value)


def test_an_attachment_and_an_account_file_are_accepted(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)
    account = add_account(cloned_database)
    insert_file(cloned_database, organization)
    insert_file(cloned_database, organization, purpose="export", account=account)


def test_the_key_is_made_from_the_identifiers_and_no_other_is_accepted(
    cloned_database: ClonedDatabase,
) -> None:
    organization = add_organization(cloned_database)
    account = add_account(cloned_database)
    other = add_organization(cloned_database)
    for key in ["org/anything/else", f"org/{other}/{uuid.uuid7()}", "../../etc/passwd"]:
        with pytest.raises(sa.exc.IntegrityError, match="storage_key_from_owner"):
            insert_file(cloned_database, organization, key=key)
    with pytest.raises(sa.exc.IntegrityError, match="storage_key_from_owner"):
        insert_file(
            cloned_database,
            organization,
            purpose="export",
            account=account,
            key=f"org/{organization}/{uuid.uuid7()}",
        )


def test_an_attachment_has_no_account_and_an_account_file_has_one(
    cloned_database: ClonedDatabase,
) -> None:
    organization = add_organization(cloned_database)
    account = add_account(cloned_database)
    with pytest.raises(sa.exc.IntegrityError, match="purpose_account"):
        insert_file(cloned_database, organization, account=account)
    with pytest.raises(sa.exc.IntegrityError, match="purpose_account"):
        insert_file(cloned_database, organization, purpose="export")


def test_a_file_needs_its_organization_and_a_unique_key(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)
    with pytest.raises(sa.exc.IntegrityError, match="fk_files_organization_id_organizations"):
        insert_file(cloned_database, uuid.uuid7())
    identifier = insert_file(cloned_database, organization)
    with pytest.raises(sa.exc.IntegrityError, match="pk_files|uq_files_storage_key"):
        owner_query(
            cloned_database,
            "INSERT INTO files (id, organization_id, purpose, storage_key, display_name) "
            f"VALUES ('{identifier}', '{organization}', 'attachment', 'org/{organization}/{identifier}', 'x')",
        )


def test_the_content_is_known_only_once_the_file_is_stored(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)
    with pytest.raises(sa.exc.IntegrityError, match="pending_has_no_content"):
        insert_file(cloned_database, organization, columns=", size_bytes", values=", 3")
    with pytest.raises(sa.exc.IntegrityError, match="ready_has_size_and_type"):
        insert_file(cloned_database, organization, state="ready")
    with pytest.raises(sa.exc.IntegrityError, match="state_known"):
        insert_file(cloned_database, organization, state="gone")
    with pytest.raises(sa.exc.IntegrityError, match="content_hash_sha256_hex"):
        insert_file(
            cloned_database,
            organization,
            state="ready",
            columns=", size_bytes, detected_type, content_hash",
            values=", 1, 'text/plain', 'XYZ'",
        )
    # The hash may stay empty: a direct upload computes it later (ADR-0058).
    insert_file(
        cloned_database,
        organization,
        state="ready",
        columns=", size_bytes, detected_type",
        values=", 1, 'text/plain'",
    )


def test_a_file_moves_from_pending_to_ready_to_deleting(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)

    async def scenario() -> tuple[object, object, object]:
        file_id = uuid.uuid7()
        async with business_session(cloned_database) as session, session.begin():
            await create_pending(
                session,
                file_id=file_id,
                organization_id=organization,
                purpose=ATTACHMENT,
                account_id=None,
                display_name="report.pdf",
            )
        async with business_session(cloned_database) as session, session.begin():
            first = await mark_ready(
                session,
                file_id=file_id,
                organization_id=organization,
                size_bytes=12,
                detected_type="application/pdf",
                content_hash=HASH,
                now=NOW,
            )
        async with business_session(cloned_database) as session, session.begin():
            second = await mark_deleting(
                session, file_id=file_id, organization_id=organization, now=NOW
            )
        return first, second, file_id

    first, second, file_id = asyncio.run(scenario())
    assert first is None
    assert second is None
    rows = owner_query(
        cloned_database,
        f"SELECT state, size_bytes, detected_type, content_hash, storage_key FROM files WHERE id = '{file_id}'",
    )
    assert rows == [("deleting", 12, "application/pdf", HASH, f"org/{organization}/{file_id}")]


def test_a_move_that_does_not_apply_changes_nothing(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)
    elsewhere = add_organization(cloned_database)
    pending = insert_file(cloned_database, organization)
    published = ready(cloned_database, organization)

    async def scenario() -> list[object]:
        async with business_session(cloned_database) as session, session.begin():
            return [
                # ready a file that is already ready, then delete one that is not ready yet
                await mark_ready(
                    session,
                    file_id=published,
                    organization_id=organization,
                    size_bytes=999,
                    detected_type="text/html",
                    content_hash=None,
                    now=NOW,
                ),
                await mark_deleting(
                    session, file_id=pending, organization_id=organization, now=NOW
                ),
                # a file of another organization is as absent as a file that does not exist
                await mark_deleting(session, file_id=published, organization_id=elsewhere, now=NOW),
                await mark_deleting(
                    session, file_id=uuid.uuid7(), organization_id=organization, now=NOW
                ),
            ]

    assert asyncio.run(scenario()) == [FileNotInState()] * 4
    states = owner_query(cloned_database, "SELECT id, state, size_bytes FROM files ORDER BY state")
    assert sorted(states, key=str) == sorted(
        [(pending, "pending", None), (published, "ready", 12)], key=str
    )


def test_two_callers_racing_for_one_move_have_one_winner(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)
    pending = insert_file(cloned_database, organization)

    async def attempt(size: int) -> object:
        async with business_session(cloned_database) as session, session.begin():
            return await mark_ready(
                session,
                file_id=pending,
                organization_id=organization,
                size_bytes=size,
                detected_type="text/plain",
                content_hash=None,
                now=NOW,
            )

    async def race() -> list[object]:
        return list(await asyncio.gather(attempt(1), attempt(2)))

    outcomes = asyncio.run(race())
    assert outcomes.count(None) == 1
    assert outcomes.count(FileNotInState()) == 1
    stored = owner_query(cloned_database, f"SELECT size_bytes FROM files WHERE id = '{pending}'")
    assert stored in ([(1,)], [(2,)])


def test_published_bytes_are_described_once_and_for_good(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)
    published = ready(cloned_database, organization)
    for change in [
        "size_bytes = 13",
        "detected_type = 'text/html'",
        f"content_hash = '{'b' * 64}'",
        "content_hash = NULL",
        "storage_key = 'org/x/y'",
        "display_name = 'other.pdf'",
        "purpose = 'export'",
        f"organization_id = '{add_organization(cloned_database)}'",
        "state = 'pending'",
        "created_at = now() - interval '1 day'",
        f"account_id = '{add_account(cloned_database)}'",
    ]:
        with pytest.raises(sa.exc.DBAPIError, match=TRIGGER):
            owner_query(cloned_database, f"UPDATE files SET {change} WHERE id = '{published}'")
    owner_query(cloned_database, f"UPDATE files SET state = 'deleting' WHERE id = '{published}'")
    with pytest.raises(sa.exc.DBAPIError, match=TRIGGER):
        owner_query(cloned_database, f"UPDATE files SET state = 'ready' WHERE id = '{published}'")
    assert owner_query(
        cloned_database, f"SELECT state, size_bytes FROM files WHERE id = '{published}'"
    ) == [("deleting", 12)]


def test_a_hash_left_empty_is_written_once(cloned_database: ClonedDatabase) -> None:
    organization = add_organization(cloned_database)
    published = insert_file(
        cloned_database,
        organization,
        state="ready",
        columns=", size_bytes, detected_type",
        values=", 1, 'text/plain'",
    )
    owner_query(
        cloned_database, f"UPDATE files SET content_hash = '{HASH}' WHERE id = '{published}'"
    )
    with pytest.raises(sa.exc.DBAPIError, match=TRIGGER):
        owner_query(
            cloned_database,
            f"UPDATE files SET content_hash = '{'c' * 64}' WHERE id = '{published}'",
        )


def test_the_application_role_writes_only_the_columns_of_a_move(
    cloned_database: ClonedDatabase,
) -> None:
    async def held() -> tuple[set[str], set[str]]:
        async with business_session(cloned_database) as session:
            columns = {
                column: bool(
                    await session.scalar(
                        sa.text("SELECT has_column_privilege(current_user, 'files', :c, 'UPDATE')"),
                        {"c": column},
                    )
                )
                for column in (
                    "id",
                    "organization_id",
                    "purpose",
                    "account_id",
                    "storage_key",
                    "display_name",
                    "detected_type",
                    "size_bytes",
                    "content_hash",
                    "upload_policy",
                    "announced_size_bytes",
                    "upload_started_at",
                    "state",
                    "created_at",
                    "updated_at",
                )
            }
            rights = {
                right: bool(
                    await session.scalar(
                        sa.text("SELECT has_table_privilege(current_user, 'files', :r)"),
                        {"r": right},
                    )
                )
                for right in ("SELECT", "INSERT", "DELETE", "TRUNCATE")
            }
        return (
            {column for column, allowed in columns.items() if allowed},
            {right for right, allowed in rights.items() if allowed},
        )

    columns, rights = asyncio.run(held())
    assert columns == {
        "state",
        "size_bytes",
        "detected_type",
        "content_hash",
        "updated_at",
        "upload_started_at",
    }
    assert rights == {"SELECT", "INSERT", "DELETE"}
