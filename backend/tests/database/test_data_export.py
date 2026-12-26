# ruff: noqa: S608  (the statements are built from identifiers the tests made themselves)
"""The data export of an account on a real database and a real disk (C08, ADR-0052, ADR-0077, ADR-0079).

The routes run against a copy of the migrated database with a storage folder; the task's work
(`produce_export`, `give_up`) is called directly, with the settings it would find. What is read back
is read as the owner role, and the archive is opened as a person would open it.
"""

import asyncio
import io
import json
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import test_file_transfers
from csrf_proof import CSRF_PROOF
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from stalled_jobs import stalled_job, sweep
from test_account_deletion import (
    add_membership,
    add_personal_organization,
    count,
    create_account,
    run_block,
    scalar,
    settings_for,
    sign_in,
    team_organization,
)
from test_file_transfers import PNG, stored_keys, upload_in_api_mode
from test_items import add_item

from app.core.clock import utc_now
from app.core.config import Settings
from app.main import create_app
from app.platform.accounts.api import GENERATE_DATA_EXPORT, GenerateDataExportArguments
from app.platform.files.consistency import expire_exports
from app.workflows.data_export import GivenUp, give_up, produce_export

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

EXPORT = "/api/account/export"
DOWNLOAD = "/api/account/export/download"
storage_folder = test_file_transfers.storage_folder


@pytest.fixture
def api(cloned_database: ClonedDatabase, storage_folder: Path) -> Iterator[TestClient]:
    settings = settings_for(cloned_database).model_copy(
        update={"storage_directory": storage_folder}
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        yield client


def task_settings(
    database: ClonedDatabase, storage_folder: Path, *, limit: int | None = None
) -> Settings:
    update: dict[str, object] = {"storage_directory": storage_folder}
    if limit is not None:
        update["export_max_size_bytes"] = limit
    return settings_for(database).model_copy(update=update)


def run_task(
    database: ClonedDatabase, settings: Settings, arguments: GenerateDataExportArguments
) -> GivenUp | None:
    from app.platform.files.setup import create_storage

    async def run() -> GivenUp | None:
        engine = engine_for(database)
        try:
            storage = create_storage(settings)
            outcome = await produce_export(engine, storage, settings, arguments)
            if outcome is not None:
                await give_up(engine, arguments, outcome.reason)
            return outcome
        finally:
            await engine.dispose()

    return asyncio.run(run())


def arguments_of(database: ClonedDatabase, account_id: str) -> GenerateDataExportArguments:
    """The arguments the route queued for the account's export."""
    ((file_id, operation),) = owner_query(
        database,
        f"SELECT f.id::text, (j.args->>'operation_id') FROM files f, procrastinate_jobs j"
        f" WHERE f.account_id = '{account_id}' AND f.purpose = 'export'"
        " AND j.task_name = 'platform.accounts.generate_data_export'",
    )
    return GenerateDataExportArguments(
        account_id=uuid.UUID(account_id),
        file_id=uuid.UUID(str(file_id)),
        operation_id=uuid.UUID(str(operation)),
    )


def events_of(database: ClonedDatabase, action: str) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT organization_id::text, actor_id::text, operation_id::text, details::text"
        f" FROM audit_events WHERE action = '{action}'",
    )


def export_state(database: ClonedDatabase, account_id: str) -> list[str]:
    rows = owner_query(
        database,
        f"SELECT state FROM files WHERE account_id = '{account_id}' AND purpose = 'export'"
        " ORDER BY created_at",
    )
    return [str(row[0]) for row in rows]


class Person:
    """An account with a personal organization, a team it is alone in, an item with a file."""

    def __init__(self, database: ClonedDatabase, api: TestClient) -> None:
        self.account_id, self.address = create_account(database)
        self.personal = add_personal_organization(database, self.account_id)
        self.alone = team_organization(database, [(self.account_id, "owner")])
        self.shared = team_organization(
            database, [(self.account_id, "member"), (create_account(database)[0], "owner")]
        )
        self.item = add_item(database, self.personal, self.account_id)
        add_item(database, self.alone, self.account_id)
        add_item(database, self.shared, self.account_id)
        assert sign_in(api, self.address).status_code == 200
        self.file_id, sent = upload_in_api_mode(api, self.personal, PNG)
        assert sent.status_code == 200
        attached = api.post(
            f"/api/orgs/{self.personal}/items/{self.item}/attachments",
            json={"file_id": self.file_id},
        )
        assert attached.status_code == 201


def open_archive(api: TestClient) -> zipfile.ZipFile:
    response = api.get(DOWNLOAD)
    assert response.status_code == 200
    return zipfile.ZipFile(io.BytesIO(response.content))


@pytest.mark.req("CASE-AUTH-037")
def test_a_request_writes_the_pending_file_the_task_and_the_event_together(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    person = Person(cloned_database, api)

    response = api.post(EXPORT)

    assert response.status_code == 202
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["state"] == "generating"
    assert response.json()["expires_at"] is None
    assert export_state(cloned_database, person.account_id) == ["pending"]
    assert (
        count(
            cloned_database,
            "procrastinate_jobs",
            "task_name = 'platform.accounts.generate_data_export'",
        )
        == 1
    )
    ((organization, actor, operation, _),) = events_of(cloned_database, "export.requested")
    assert (organization, actor) == (person.personal, person.account_id)
    assert str(operation) in str(
        owner_query(cloned_database, "SELECT args::text FROM procrastinate_jobs")
    )
    assert api.get(DOWNLOAD).status_code == 404  # nothing ready yet
    assert api.get(EXPORT).json()["state"] == "generating"
    # Another request while one is being generated changes nothing.
    assert api.post(EXPORT).status_code == 409
    assert export_state(cloned_database, person.account_id) == ["pending"]
    assert count(cloned_database, "audit_events", "action = 'export.requested'") == 1


@pytest.mark.req("CASE-AUTH-037")
def test_an_event_that_cannot_be_written_rolls_the_request_back(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = Person(cloned_database, api)

    class EventNotWrittenError(Exception):
        pass

    async def failing(*_: object, **__: object) -> None:
        raise EventNotWrittenError

    monkeypatch.setattr("app.platform.accounts.export_routes.record_event", failing)
    with pytest.raises(EventNotWrittenError):
        api.post(EXPORT)

    assert export_state(cloned_database, person.account_id) == []
    assert count(cloned_database, "procrastinate_jobs") == 0
    assert count(cloned_database, "audit_events", "action LIKE 'export.%'") == 0


@pytest.mark.req("CASE-AUTH-033")
def test_the_task_stores_an_archive_of_the_data_of_the_person_alone(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)

    outcome = run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )

    assert outcome is None
    assert export_state(cloned_database, person.account_id) == ["ready"]
    ((organization, _, operation, _),) = events_of(cloned_database, "export.completed")
    assert organization == person.personal
    assert operation == events_of(cloned_database, "export.requested")[0][2]
    status = api.get(EXPORT).json()
    assert status["state"] == "ready"
    assert status["expires_at"] > status["requested_at"]
    archive = open_archive(api)
    names = archive.namelist()
    assert "data.json" in names
    document = json.loads(archive.read("data.json"))
    assert document["account"]["email"] == person.address
    assert document["account"]["display_name"] == "Ada"
    assert document["settings"] == {"theme": "dark"}
    assert [t["version"] for t in document["terms_acceptances"]] == ["2026-12"]
    memberships = {m["organization_id"]: m for m in document["memberships"]}
    assert set(memberships) == {person.personal, person.alone, person.shared}
    assert memberships[person.personal]["data_included"] is True
    assert memberships[person.alone]["data_included"] is True
    assert memberships[person.shared]["data_included"] is False
    # Only the organizations the person is alone in carry their data.
    assert {o["id"] for o in document["organizations"]} == {person.personal, person.alone}
    personal = next(o for o in document["organizations"] if o["id"] == person.personal)
    (attachment,) = personal["items"][0]["attachments"]
    assert attachment["file_id"] == person.file_id
    assert attachment["included"] is True
    assert attachment["path"] == f"files/{person.file_id}-{attachment['name']}"
    assert archive.read(attachment["path"]) == PNG
    assert not any(person.shared in str(entry) for entry in document["organizations"])
    # The previous export is not part of the next one, and nothing but the archive is left over.
    assert len([key for key in stored_keys(storage_folder) if key.startswith("account/")]) == 1


@pytest.mark.req("CASE-AUTH-033")
def test_a_second_export_replaces_the_first_and_runs_once_per_request(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    first = arguments_of(cloned_database, person.account_id)
    settings = task_settings(cloned_database, storage_folder)
    assert run_task(cloned_database, settings, first) is None
    # Run again, as a retry or a duplicate job would: nothing more is written.
    assert run_task(cloned_database, settings, first) is None
    assert count(cloned_database, "audit_events", "action = 'export.completed'") == 1

    owner_query(cloned_database, "DELETE FROM procrastinate_jobs")
    assert api.post(EXPORT).status_code == 202

    assert sorted(export_state(cloned_database, person.account_id)) == ["deleting", "pending"]
    assert api.get(DOWNLOAD).status_code == 404  # the new one is not ready, the old one is replaced


@pytest.mark.req("CASE-AUTH-033")
def test_only_the_account_itself_can_read_or_download_its_export(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )
    assert api.get(DOWNLOAD).status_code == 200
    # The owner of an organization the person belongs to, and a stranger, are other accounts.
    owner_id, owner_address = create_account(cloned_database)
    stranger_id, stranger_address = create_account(cloned_database)
    for other_id, other_address in ((owner_id, owner_address), (stranger_id, stranger_address)):
        add_personal_organization(cloned_database, other_id)
        owner_query(
            cloned_database, f"DELETE FROM sessions WHERE account_id = '{person.account_id}'"
        )
        add_membership(cloned_database, person.alone, other_id, "owner")
        assert sign_in(api, other_address).status_code == 200

        assert api.get(DOWNLOAD).status_code == 404
        assert api.get(EXPORT).status_code == 404
        assert api.post(EXPORT).status_code == 202  # their own, not the person's
    assert export_state(cloned_database, person.account_id) == ["ready"]


@pytest.mark.req("CASE-AUTH-037")
def test_the_download_needs_a_recent_proof_of_identity(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )
    owner_query(
        cloned_database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'"
        f" WHERE account_id = '{person.account_id}'",
    )

    refused = api.get(DOWNLOAD)

    assert refused.status_code == 403
    assert refused.json()["code"] == "reauthentication_required"
    assert api.get(EXPORT).status_code == 200  # reading where it stands needs only the session


@pytest.mark.req("CASE-AUTH-035")
def test_an_expired_export_is_refused_at_once_and_marked_for_deletion(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )
    owner_query(
        cloned_database,
        "UPDATE files SET updated_at = now() - interval '8 days'"
        f" WHERE account_id = '{person.account_id}'",
    )

    # Refused before any purge has run.
    assert api.get(DOWNLOAD).status_code == 404
    assert api.get(EXPORT).status_code == 404

    async def purge() -> int:
        engine = engine_for(cloned_database)
        try:
            from app.core.database import create_session_factory

            return await expire_exports(create_session_factory(engine), now=utc_now())
        finally:
            await engine.dispose()

    assert asyncio.run(purge()) == 1
    assert export_state(cloned_database, person.account_id) == ["deleting"]


@pytest.mark.req("CASE-AUTH-035")
def test_a_recent_export_is_not_marked_for_deletion(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )
    owner_query(
        cloned_database,
        "UPDATE files SET updated_at = now() - interval '6 days'"
        f" WHERE account_id = '{person.account_id}'",
    )

    async def purge() -> int:
        from app.core.database import create_session_factory

        engine = engine_for(cloned_database)
        try:
            return await expire_exports(create_session_factory(engine), now=utc_now())
        finally:
            await engine.dispose()

    assert asyncio.run(purge()) == 0
    assert api.get(DOWNLOAD).status_code == 200


@pytest.mark.req("CASE-AUTH-034")
def test_an_export_is_refused_once_access_is_revoked(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    arguments = arguments_of(cloned_database, person.account_id)
    # The account is blocked for its deletion between the request and the task's run.
    run_block(cloned_database, person.account_id)

    outcome = run_task(cloned_database, task_settings(cloned_database, storage_folder), arguments)

    assert outcome == GivenUp("access_revoked")
    assert export_state(cloned_database, person.account_id) == ["deleting"]
    assert not [key for key in stored_keys(storage_folder) if key.startswith("account/")]
    assert count(cloned_database, "audit_events", "action = 'export.completed'") == 0
    ((organization, _, operation, details),) = events_of(cloned_database, "export.failed")
    assert organization == person.personal
    assert operation == events_of(cloned_database, "export.requested")[0][2]
    assert json.loads(str(details)) == {"reason": "access_revoked"}
    # And the person can reach nothing any more: the session went with the block.
    assert api.get(EXPORT).status_code == 401
    assert api.get(DOWNLOAD).status_code == 401


@pytest.mark.req("CASE-AUTH-034")
def test_a_ready_export_cannot_be_downloaded_once_access_is_revoked(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )
    assert api.get(DOWNLOAD).status_code == 200

    run_block(cloned_database, person.account_id)

    assert api.get(DOWNLOAD).status_code == 401
    assert (
        scalar(cloned_database, f"SELECT status FROM accounts WHERE id = '{person.account_id}'")
        == "being_deleted"
    )


@pytest.mark.req("CASE-AUTH-036")
def test_an_export_over_the_size_limit_is_given_up_with_its_reason(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)

    outcome = run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder, limit=10),
        arguments_of(cloned_database, person.account_id),
    )

    assert outcome == GivenUp("too_large")
    assert export_state(cloned_database, person.account_id) == ["deleting"]
    assert not [key for key in stored_keys(storage_folder) if key.startswith("account/")]
    ((_, _, _, details),) = events_of(cloned_database, "export.failed")
    assert json.loads(str(details)) == {"reason": "too_large"}
    assert api.get(EXPORT).status_code == 404
    # Nothing is stuck: a new request is accepted.
    owner_query(cloned_database, "DELETE FROM procrastinate_jobs")
    assert api.post(EXPORT).status_code == 202


@pytest.mark.req("CASE-AUTH-037")
def test_a_request_without_storage_is_refused_before_anything_is_written(
    cloned_database: ClonedDatabase,
) -> None:
    without_storage = settings_for(cloned_database).model_copy(update={"storage_directory": None})
    with TestClient(create_app(without_storage), headers=CSRF_PROOF) as api:
        account_id, address = create_account(cloned_database)
        add_personal_organization(cloned_database, account_id)
        assert sign_in(api, address).status_code == 200

        response = api.post(EXPORT)

    assert response.status_code == 503
    assert export_state(cloned_database, account_id) == []
    assert count(cloned_database, "procrastinate_jobs") == 0


@pytest.mark.req("CASE-AUTH-034")
def test_access_lost_while_the_archive_is_built_delivers_nothing(
    api: TestClient,
    cloned_database: ClonedDatabase,
    storage_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.storage import LocalFileStorage

    person = Person(cloned_database, api)
    api.post(EXPORT)
    arguments = arguments_of(cloned_database, person.account_id)
    written = LocalFileStorage.write

    async def blocked_before_the_write(self: LocalFileStorage, key: str, chunks: object) -> object:
        # The account is blocked between the first check and the publication.
        await asyncio.to_thread(run_block, cloned_database, person.account_id)
        return await written(self, key, chunks)  # type: ignore[arg-type]

    monkeypatch.setattr(LocalFileStorage, "write", blocked_before_the_write)

    outcome = run_task(cloned_database, task_settings(cloned_database, storage_folder), arguments)

    assert outcome == GivenUp("access_revoked")
    assert export_state(cloned_database, person.account_id) == ["deleting"]
    assert not [key for key in stored_keys(storage_folder) if key.startswith("account/")]
    ((_, _, _, details),) = events_of(cloned_database, "export.failed")
    assert json.loads(str(details)) == {"reason": "access_revoked"}
    assert count(cloned_database, "audit_events", "action = 'export.completed'") == 0


@pytest.mark.req("CASE-AUTH-037")
def test_an_export_that_never_finished_is_replaced_by_a_new_request(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    person = Person(cloned_database, api)
    assert api.post(EXPORT).status_code == 202
    # The worker died: no job is waiting any more, and the file is old.
    owner_query(cloned_database, "DELETE FROM procrastinate_jobs")
    assert api.post(EXPORT).status_code == 409  # too recent to be taken for lost
    # The table keeps a file's identity fixed with a trigger: the test ages the row without it.
    owner_query(cloned_database, "ALTER TABLE files DISABLE TRIGGER USER")
    owner_query(
        cloned_database,
        "UPDATE files SET created_at = now() - interval '2 hours'"
        f" WHERE account_id = '{person.account_id}'",
    )
    owner_query(cloned_database, "ALTER TABLE files ENABLE TRIGGER USER")

    assert api.post(EXPORT).status_code == 202

    assert sorted(export_state(cloned_database, person.account_id)) == ["deleting", "pending"]
    ((_, _, operation, details),) = events_of(cloned_database, "export.failed")
    assert json.loads(str(details)) == {"reason": "interrupted"}
    assert operation is None


@pytest.mark.req("CASE-AUTH-033")
def test_an_object_gone_from_storage_leaves_no_empty_entry_and_says_so(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    for path in storage_folder.rglob(person.file_id):
        path.unlink()
    api.post(EXPORT)

    outcome = run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )

    assert outcome is None
    archive = open_archive(api)
    assert archive.namelist() == ["data.json"]
    document = json.loads(archive.read("data.json"))
    personal = next(o for o in document["organizations"] if o["id"] == person.personal)
    assert personal["items"][0]["attachments"][0]["included"] is False


def test_an_organization_route_cannot_reach_an_export_file(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    run_task(
        cloned_database,
        task_settings(cloned_database, storage_folder),
        arguments_of(cloned_database, person.account_id),
    )
    ((export_id,),) = owner_query(
        cloned_database, f"SELECT id::text FROM files WHERE account_id = '{person.account_id}'"
    )

    # The person owns the organization the export is filed in, and still cannot reach it there.
    assert api.get(f"/api/orgs/{person.personal}/files/{export_id}/content").status_code == 404
    assert api.get(f"/api/orgs/{person.personal}/files/{export_id}").status_code == 404


@pytest.mark.req("CASE-AUTH-037")
def test_a_late_failure_does_not_take_back_an_export_that_was_delivered(
    api: TestClient, cloned_database: ClonedDatabase, storage_folder: Path
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    arguments = arguments_of(cloned_database, person.account_id)
    settings = task_settings(cloned_database, storage_folder)
    assert run_task(cloned_database, settings, arguments) is None

    async def late_give_up() -> None:
        engine = engine_for(cloned_database)
        try:
            await give_up(engine, arguments, "error")
        finally:
            await engine.dispose()

    asyncio.run(late_give_up())

    assert export_state(cloned_database, person.account_id) == ["ready"]
    assert api.get(DOWNLOAD).status_code == 200
    assert count(cloned_database, "audit_events", "action = 'export.failed'") == 0


@pytest.mark.req("CASE-AUTH-037")
def test_the_last_attempt_of_a_failing_task_gives_the_export_up_with_the_error_reason(
    api: TestClient,
    cloned_database: ClonedDatabase,
    storage_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.platform.tasks.api import TaskRun
    from app.workflows.data_export import generate_data_export

    person = Person(cloned_database, api)
    api.post(EXPORT)
    arguments = arguments_of(cloned_database, person.account_id)
    settings = task_settings(cloned_database, storage_folder)
    monkeypatch.setattr("app.workflows.data_export.load_settings", lambda: settings)
    monkeypatch.setattr("app.core.config.load_settings", lambda: settings)

    async def failing(*_: object, **__: object) -> None:
        raise OSError("the disk is away")

    monkeypatch.setattr("app.workflows.data_export.build_archive", failing)
    monkeypatch.setenv("APP_DATABASE_URL", cloned_database.application_url)
    monkeypatch.setattr(
        "app.workflows.data_export.create_database_engine", lambda _: engine_for(cloned_database)
    )

    # An earlier attempt is retried and leaves the file pending; the last one gives it up.
    with pytest.raises(OSError, match="disk"):
        asyncio.run(generate_data_export(arguments, TaskRun(1, is_last_attempt=False)))
    assert export_state(cloned_database, person.account_id) == ["pending"]
    with pytest.raises(OSError, match="disk"):
        asyncio.run(generate_data_export(arguments, TaskRun(5, is_last_attempt=True)))

    assert export_state(cloned_database, person.account_id) == ["deleting"]
    ((_, _, _, details),) = events_of(cloned_database, "export.failed")
    assert json.loads(str(details)) == {"reason": "error"}


@pytest.mark.req("CASE-AUTH-037")
def test_an_aborted_last_attempt_gives_the_export_up_as_interrupted(
    api: TestClient,
    cloned_database: ClonedDatabase,
    storage_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.platform.tasks.api import TaskRun
    from app.workflows.data_export import generate_data_export

    person = Person(cloned_database, api)
    api.post(EXPORT)
    arguments = arguments_of(cloned_database, person.account_id)
    settings = task_settings(cloned_database, storage_folder)
    monkeypatch.setattr("app.workflows.data_export.load_settings", lambda: settings)

    async def aborted(*_: object, **__: object) -> None:
        # What the worker's abort does to the task at its next await (ADR-0080).
        raise asyncio.CancelledError

    monkeypatch.setattr("app.workflows.data_export.build_archive", aborted)
    monkeypatch.setattr(
        "app.workflows.data_export.create_database_engine", lambda _: engine_for(cloned_database)
    )

    # No retry follows an aborted last attempt: it gives the export up, and the cancellation
    # still reaches the worker.
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(generate_data_export(arguments, TaskRun(5, is_last_attempt=True)))

    assert export_state(cloned_database, person.account_id) == ["deleting"]
    ((_, _, operation, details),) = events_of(cloned_database, "export.failed")
    assert json.loads(str(details)) == {"reason": "interrupted"}
    assert operation == events_of(cloned_database, "export.requested")[0][2]


@pytest.mark.req("CASE-JOBS-005")
def test_an_export_stalled_on_its_last_attempt_is_given_up_as_interrupted(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = Person(cloned_database, api)
    api.post(EXPORT)
    arguments = arguments_of(cloned_database, person.account_id).model_dump(mode="json")
    owner_query(cloned_database, "DELETE FROM procrastinate_jobs")

    fourth = stalled_job(cloned_database, GENERATE_DATA_EXPORT.name, arguments, earlier_attempts=3)
    assert sweep(cloned_database, monkeypatch).retried == (fourth,)
    assert export_state(cloned_database, person.account_id) == ["pending"]

    fifth = stalled_job(cloned_database, GENERATE_DATA_EXPORT.name, arguments, earlier_attempts=4)
    assert sweep(cloned_database, monkeypatch).failed == (fifth,)
    assert export_state(cloned_database, person.account_id) == ["deleting"]
    ((_, _, operation, details),) = events_of(cloned_database, "export.failed")
    assert json.loads(str(details)) == {"reason": "interrupted"}
    assert operation == events_of(cloned_database, "export.requested")[0][2]


@pytest.mark.req("CASE-AUTH-037")
def test_an_aborted_attempt_that_will_be_retried_leaves_the_export_pending(
    api: TestClient,
    cloned_database: ClonedDatabase,
    storage_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.platform.tasks.api import TaskRun
    from app.workflows.data_export import generate_data_export

    person = Person(cloned_database, api)
    api.post(EXPORT)
    arguments = arguments_of(cloned_database, person.account_id)
    settings = task_settings(cloned_database, storage_folder)
    monkeypatch.setattr("app.workflows.data_export.load_settings", lambda: settings)

    async def aborted(*_: object, **__: object) -> None:
        # What the worker's abort does to the task at its next await (ADR-0080).
        raise asyncio.CancelledError

    monkeypatch.setattr("app.workflows.data_export.build_archive", aborted)
    monkeypatch.setattr(
        "app.workflows.data_export.create_database_engine", lambda _: engine_for(cloned_database)
    )

    # The queue retries an aborted job while attempts remain (ADR-0211), so it has not given up.
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(generate_data_export(arguments, TaskRun(1, is_last_attempt=False)))

    assert export_state(cloned_database, person.account_id) == ["pending"]
    assert events_of(cloned_database, "export.failed") == []
