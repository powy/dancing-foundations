"""The task that generates the data export of an account (C08, ADR-0052, ADR-0077, ADR-0080).

The route wrote the `pending` file and queued this task in one transaction. The task:

1. checks that the account still has access, and reads its data and the data of the
   organizations it is the only member of (a transaction, read only);
2. builds the ZIP archive on the local disk, one file at a time, reading each object from storage
   with no transaction open and never holding an archive or a file in memory; `data.json` goes in
   last, since it says which files made it;
3. stores the archive under the file's key and, in one transaction, checks the access once more,
   makes the file `ready` and writes `export.completed`.

An export that cannot be delivered for a reason that retrying will not change (the account lost
its access, the archive is over the size limit) ends at once: the file is given up, `export.failed`
carries the reason, and nothing is delivered. Any other failure is retried, and the last attempt
gives up the same way before the error is raised. The task is idempotent: a run that finds the
file no longer `pending` does nothing. A task asked to abort is cancelled at its next await, between
two files at the latest (ADR-0080), and its temporary folder goes with it; the queue retries it
like a failed one while attempts remain, and an aborted last attempt gives the export up as
`interrupted`, as does the sweep of stalled jobs for a worker that died on it.
"""

import asyncio
import datetime as dt
import json
import logging
import re
import tempfile
import uuid
import zipfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.clock import format_instant, utc_now
from app.core.config import Settings, load_settings
from app.core.database import create_database_engine
from app.core.storage import FileNotFoundInStorage, FileStorage
from app.core.unit_of_work import unit_of_work
from app.features.items.data_export import ExportedItem, read_items_for_export
from app.platform.accounts.api import (
    ARCHIVE_TYPE,
    GENERATE_DATA_EXPORT,
    AccountExport,
    GenerateDataExportArguments,
    account_may_be_exported,
    read_account_for_export,
)
from app.platform.audit.api import (
    EXPORT_COMPLETED,
    EXPORT_FAILED,
    ExportFailure,
    ExportFailureDetails,
    NoDetails,
    Target,
    account_actor,
    record_event,
)
from app.platform.files.api import (
    EXPORT,
    PENDING,
    File,
    FileNotInState,
    abandon_account_file,
    create_storage,
    mark_ready,
    read_latest_account_file,
    read_ready_files,
)
from app.platform.organizations.api import (
    ExportedMembership,
    read_memberships_for_export,
)
from app.platform.tasks.api import TaskRun, register_task

logger = logging.getLogger(__name__)

# Retried for about 13 minutes, as the file tasks: a storage that is away comes back.
RETRIES = 4
BACKOFF_BASE_SECONDS = 5
FORMAT_VERSION = 1
CHUNK_SIZE = 1024 * 1024
FILES_FOLDER = "files"
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f/\\]")


@dataclass(frozen=True)
class ExportFile:
    """A file of an organization the export carries: where it is stored and where it goes in the archive."""

    id: uuid.UUID
    name: str
    type: str
    size_bytes: int
    storage_key: str
    archive_path: str


@dataclass(frozen=True)
class CollectedOrganization:
    membership: ExportedMembership
    items: tuple[ExportedItem, ...]
    files: tuple[ExportFile, ...]


@dataclass(frozen=True)
class Collected:
    """Everything the archive holds, read in one transaction."""

    account: AccountExport
    memberships: tuple[ExportedMembership, ...]
    organizations: tuple[CollectedOrganization, ...]
    file: File

    @property
    def files(self) -> tuple[ExportFile, ...]:
        return tuple(f for organization in self.organizations for f in organization.files)


@dataclass(frozen=True)
class GivenUp:
    """The export cannot be delivered, and retrying would not change that."""

    reason: ExportFailure


def archive_path_of(file_id: uuid.UUID, display_name: str) -> str:
    """Where a file goes in the archive: `files/<identifier>-<display name>`, the name made safe.

    The identifier makes the path unique and is what `data.json` refers to; the name is only
    there for the person to recognize the file, with no separator or control character in it.
    """
    return f"{FILES_FOLDER}/{file_id}-{_UNSAFE_NAME.sub('_', display_name)}"


def document_of(
    collected: Collected, generated_at: dt.datetime, missing: frozenset[uuid.UUID]
) -> dict[str, Any]:
    """The content of `data.json`: pure, from what was read and the files that were not found."""
    account = collected.account
    files = {f.id: f for f in collected.files}

    def attachment(file_id: uuid.UUID) -> dict[str, Any]:
        stored = files.get(file_id)
        if stored is None:
            return {"file_id": str(file_id), "included": False}
        return {
            "file_id": str(file_id),
            "name": stored.name,
            "type": stored.type,
            "size_bytes": stored.size_bytes,
            "included": file_id not in missing,
            "path": None if file_id in missing else stored.archive_path,
        }

    def item(exported: ExportedItem) -> dict[str, Any]:
        return {
            "id": str(exported.id),
            "title": exported.title,
            "description": exported.description,
            "created_by": str(exported.created_by),
            "created_at": format_instant(exported.created_at),
            "updated_at": format_instant(exported.updated_at),
            "attachments": [attachment(file_id) for file_id in exported.attachment_file_ids],
        }

    return {
        "format_version": FORMAT_VERSION,
        "generated_at": format_instant(generated_at),
        "account": {
            "id": str(account.account_id),
            "email": account.email,
            "email_verified": account.email_verified,
            "display_name": account.display_name,
        },
        "settings": account.settings,
        "terms_acceptances": [
            {"version": t.version, "accepted_at": format_instant(t.accepted_at)}
            for t in account.terms
        ],
        "memberships": [
            {
                "organization_id": str(m.organization_id),
                "name": m.name,
                "personal": m.is_personal,
                "role": m.role,
                "joined_at": format_instant(m.joined_at),
                # A shared organization belongs to its other members too: its owners export it.
                "data_included": m.is_sole_member,
            }
            for m in collected.memberships
        ],
        "organizations": [
            {
                "id": str(o.membership.organization_id),
                "name": o.membership.name,
                "personal": o.membership.is_personal,
                "items": [item(i) for i in o.items],
            }
            for o in collected.organizations
        ],
    }


async def generate_data_export(arguments: GenerateDataExportArguments, run: TaskRun) -> None:
    """Generate the archive of an account's data and make it downloadable; idempotent."""
    settings = load_settings()
    storage = create_storage(settings)
    engine = create_database_engine(settings)
    try:
        try:
            outcome = await produce_export(engine, storage, settings, arguments)
        except asyncio.CancelledError:
            # Aborted (ADR-0080): the library retries an aborted job like a failed one while
            # attempts remain (ADR-0211), so only the last attempt gives the export up; that is
            # shielded from the cancellation that is under way.
            if run.is_last_attempt:
                await asyncio.shield(give_up(engine, arguments, "interrupted"))
            raise
        except Exception:
            # Retried; the last attempt gives the export up, so the person is not left waiting.
            if run.is_last_attempt:
                await give_up(engine, arguments, "error")
            raise
        if outcome is not None:
            await give_up(engine, arguments, outcome.reason)
    finally:
        await engine.dispose()


async def produce_export(
    engine: AsyncEngine,
    storage: FileStorage | None,
    settings: Settings,
    arguments: GenerateDataExportArguments,
) -> GivenUp | None:
    """Read, build and store the archive, then publish it; `None` when it was delivered or is moot."""
    if storage is None:
        raise RuntimeError("no file storage is configured: the data export cannot be stored")
    async with unit_of_work(engine) as session:
        pending = await read_latest_account_file(
            session, account_id=arguments.account_id, purpose=EXPORT, states=(PENDING,)
        )
        if pending is None or pending.id != arguments.file_id:
            return None  # an earlier run delivered it, or it was given up or replaced
        if not await account_may_be_exported(session, arguments.account_id):
            return GivenUp("access_revoked")
        collected = await collect(session, arguments.account_id, pending)
    if sum(f.size_bytes for f in collected.files) > settings.export_max_size_bytes:
        return GivenUp("too_large")
    with tempfile.TemporaryDirectory(prefix="export-") as folder:
        archive = Path(folder) / "archive.zip"
        built = await build_archive(storage, collected, archive, settings.export_max_size_bytes)
        if isinstance(built, GivenUp):
            return built
        stored = await storage.write(collected.file.storage_key, read_chunks(archive))
    async with unit_of_work(engine) as session:
        now = utc_now()
        allowed = await account_may_be_exported(session, arguments.account_id)
        moved = (
            await mark_ready(
                session,
                file_id=collected.file.id,
                organization_id=collected.file.organization_id,
                size_bytes=stored.size_bytes,
                detected_type=ARCHIVE_TYPE,
                content_hash=stored.content_hash,
                now=now,
            )
            if allowed
            else FileNotInState()
        )
        if moved is None:
            await record_event(
                session,
                EXPORT_COMPLETED,
                account_actor(arguments.account_id),
                collected.file.organization_id,
                Target("account", arguments.account_id),
                NoDetails(),
                now,
                arguments.operation_id,
            )
            return None
    # Not delivered. With access, the file was moved by someone else (another run delivered it,
    # or the cleanup took it) and its object is theirs to keep or to remove.
    if allowed:
        return None
    # Nothing may stay in storage for a person who lost access.
    await storage.delete(collected.file.storage_key)
    return GivenUp("access_revoked")


async def collect(session: AsyncSession, account_id: uuid.UUID, file: File) -> Collected:
    """Read the account's data and, for each organization it is alone in, the items and their files."""
    account = await read_account_for_export(session, account_id)
    if account is None:
        raise RuntimeError("the account to export does not exist")
    memberships = await read_memberships_for_export(session, account_id)
    organizations: list[CollectedOrganization] = []
    for membership in memberships:
        if not membership.is_sole_member:
            continue
        items = await read_items_for_export(session, membership.organization_id)
        file_ids = [file_id for item in items for file_id in item.attachment_file_ids]
        ready = await read_ready_files(
            session, file_ids=file_ids, organization_id=membership.organization_id
        )
        organizations.append(
            CollectedOrganization(
                membership=membership,
                items=tuple(items),
                files=tuple(
                    ExportFile(
                        id=stored.id,
                        name=stored.display_name,
                        type=stored.detected_type or "application/octet-stream",
                        size_bytes=stored.size_bytes or 0,
                        storage_key=stored.storage_key,
                        archive_path=archive_path_of(stored.id, stored.display_name),
                    )
                    for stored in ready.values()
                ),
            )
        )
    return Collected(account, tuple(memberships), tuple(organizations), file)


async def build_archive(
    storage: FileStorage, collected: Collected, path: Path, max_size: int
) -> None | GivenUp:
    """Write the archive at `path`; `GivenUp("too_large")` as soon as it passes the size limit.

    The zip library is synchronous: every call that touches the disk goes to a thread. Each
    object is read from storage a chunk at a time, so no file is ever held whole in memory.
    """
    missing: set[uuid.UUID] = set()
    archive = await asyncio.to_thread(zipfile.ZipFile, path, "w", zipfile.ZIP_DEFLATED)
    try:
        for exported in collected.files:
            try:
                await _add_file(storage, archive, exported)
            except FileNotFoundInStorage:
                logger.error("a ready file has no object", extra={"file_id": str(exported.id)})  # noqa: TRY400
                missing.add(exported.id)
            if (await asyncio.to_thread(path.stat)).st_size > max_size:
                return GivenUp("too_large")
        document = json.dumps(
            document_of(collected, utc_now(), frozenset(missing)), indent=2, ensure_ascii=False
        )
        await asyncio.to_thread(archive.writestr, "data.json", document.encode())
    finally:
        await asyncio.to_thread(archive.close)
    if (await asyncio.to_thread(path.stat)).st_size > max_size:
        return GivenUp("too_large")
    return None


async def _add_file(storage: FileStorage, archive: zipfile.ZipFile, exported: ExportFile) -> None:
    stream = storage.read(exported.storage_key)
    # The first chunk is read before the entry is opened: a missing object leaves no empty entry.
    first = await anext(stream, b"")
    entry = await asyncio.to_thread(archive.open, exported.archive_path, "w", force_zip64=True)
    try:
        await asyncio.to_thread(entry.write, first)
        async for chunk in stream:
            await asyncio.to_thread(entry.write, chunk)
    finally:
        await asyncio.to_thread(entry.close)


async def read_chunks(path: Path) -> AsyncIterator[bytes]:
    """The archive's bytes a chunk at a time, read in a thread."""
    handle = await asyncio.to_thread(path.open, "rb")
    try:
        while chunk := await asyncio.to_thread(handle.read, CHUNK_SIZE):
            yield chunk
    finally:
        await asyncio.to_thread(handle.close)


async def give_up(
    engine: AsyncEngine, arguments: GenerateDataExportArguments, reason: ExportFailure
) -> None:
    """End the export without delivering it: the file goes to `deleting`, `export.failed` says why.

    Idempotent: once the file is not `pending` any more, nothing more is written.
    """
    async with unit_of_work(engine) as session:
        now = utc_now()
        organization_id = await abandon_account_file(
            session, file_id=arguments.file_id, account_id=arguments.account_id, now=now
        )
        if organization_id is None:
            return
        await record_event(
            session,
            EXPORT_FAILED,
            account_actor(arguments.account_id),
            organization_id,
            Target("account", arguments.account_id),
            ExportFailureDetails(reason=reason),
            now,
            arguments.operation_id,
        )


async def give_up_export(arguments: GenerateDataExportArguments) -> None:
    """Give up the export of a worker that died on the last attempt, as an aborted one is."""
    engine = create_database_engine(load_settings())
    try:
        await give_up(engine, arguments, "interrupted")
    finally:
        await engine.dispose()


register_task(
    GENERATE_DATA_EXPORT,
    generate_data_export,
    retries=RETRIES,
    backoff_base_seconds=BACKOFF_BASE_SECONDS,
    give_up=give_up_export,
    no_retry_reason=(
        "a failed export cannot be resumed, its file is given up; the person requests a new one"
    ),
)
