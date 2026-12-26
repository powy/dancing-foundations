"""The periodic tasks that keep the rows and the objects consistent (ADR-0059, ADR-0053).

Importing this module registers them, and `known_tasks.py` imports it for the worker and the
operations command line. Each is idempotent, holds no transaction while it calls storage, and is
short: a run stops after a bounded number of batches and the next tick goes on. With no storage
configured they do nothing and say so.
"""

import logging

from pydantic import BaseModel, ConfigDict

from app.core.clock import utc_now
from app.core.config import load_settings
from app.core.database import create_database_engine, create_session_factory
from app.platform.files.consistency import (
    cleanup_stale_uploads,
    cleanup_unattached_files,
    expire_exports,
    reconcile_storage,
    remove_marked_files,
)
from app.platform.files.deletion import (
    DELETE_ACCOUNT_OBJECTS,
    DELETE_ORGANIZATION_OBJECTS,
    DeleteAccountObjectsArguments,
    DeleteOrganizationObjectsArguments,
    remove_account_objects,
    remove_organization_objects,
)
from app.platform.files.policies import UPLOAD_POLICIES
from app.platform.files.setup import create_storage
from app.platform.tasks.api import TaskDefinition, TaskRun, register_task

logger = logging.getLogger(__name__)

CLEANUP_STALE_UPLOADS = "platform.files.cleanup_stale_uploads"
DELETE_MARKED_FILES = "platform.files.delete_marked_files"
RECONCILE_STORAGE = "platform.files.reconcile_storage"
EXPIRE_EXPORTS = "platform.files.expire_exports"

# Hourly, a few minutes off the hour so projects do not all start at once.
CLEANUP_CRON = "7 * * * *"
# Every five minutes: a deleted file's object is gone within minutes, never held for a day.
DELETE_CRON = "*/5 * * * *"
# Daily, at a quiet hour: it lists the whole storage.
RECONCILE_CRON = "27 4 * * *"
# Hourly, off the hour: an export is refused at its expiry anyway, so the space is the only hurry.
EXPIRE_EXPORTS_CRON = "17 * * * *"
# Retried for about 13 minutes, as the email task: a storage that is away comes back.
OBJECT_REMOVAL_RETRIES = 4


class TickArguments(BaseModel):
    """A periodic call passes only the tick's time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp: int


async def cleanup(_: TickArguments, __: TaskRun) -> None:
    """Mark the uploads left `pending`, and the files never attached, past their delay as `deleting`."""
    engine = create_database_engine(load_settings())
    try:
        session_factory = create_session_factory(engine)
        now = utc_now()
        marked = await cleanup_stale_uploads(session_factory, now=now)
        unattached = await cleanup_unattached_files(session_factory, now=now)
    finally:
        await engine.dispose()
    logger.info("marked %d stale uploads and %d unattached files for deletion", marked, unattached)


async def delete_marked(_: TickArguments, __: TaskRun) -> None:
    """Remove the objects of the files marked `deleting`, then their rows."""
    settings = load_settings()
    storage = create_storage(settings)
    if storage is None:
        logger.warning("no file storage is configured: the marked files are left as they are")
        return
    engine = create_database_engine(settings)
    try:
        removed = await remove_marked_files(create_session_factory(engine), storage, now=utc_now())
    finally:
        await engine.dispose()
    logger.info("removed %d deleted files", removed)


async def expire_export_files(_: TickArguments, __: TaskRun) -> None:
    """Mark the data exports past their retention as `deleting`; the delete task removes them."""
    engine = create_database_engine(load_settings())
    try:
        marked = await expire_exports(create_session_factory(engine), now=utc_now())
    finally:
        await engine.dispose()
    logger.info("marked %d expired data exports for deletion", marked)


async def reconcile(_: TickArguments, __: TaskRun) -> None:
    """Count the stored objects no row names; delete nothing."""
    settings = load_settings()
    storage = create_storage(settings)
    if storage is None:
        logger.warning("no file storage is configured: nothing to reconcile")
        return
    engine = create_database_engine(settings)
    try:
        report = await reconcile_storage(create_session_factory(engine), storage, now=utc_now())
    finally:
        await engine.dispose()
    level = logging.WARNING if report.orphans else logging.INFO
    logger.log(
        level,
        "reconciliation: %d objects scanned, %d with no row, %d too recent to count",
        report.scanned,
        report.orphans,
        report.too_recent,
        extra={
            "orphan_objects": report.orphans,
            "oldest_orphan_at": None
            if report.oldest_orphan_at is None
            else str(report.oldest_orphan_at),
        },
    )


async def delete_organization_objects(
    arguments: DeleteOrganizationObjectsArguments, _: TaskRun
) -> None:
    """Remove the objects of an organization that was deleted; idempotent."""
    storage = create_storage(load_settings())
    if storage is None:
        raise RuntimeError(
            "no file storage is configured: the objects of a deleted organization stay"
        )
    removed = await remove_organization_objects(
        storage, arguments.organization_id, sorted(UPLOAD_POLICIES)
    )
    logger.info("removed %d objects of a deleted organization", removed)


async def delete_account_objects(arguments: DeleteAccountObjectsArguments, _: TaskRun) -> None:
    """Remove the objects of an account that is being deleted; idempotent."""
    storage = create_storage(load_settings())
    if storage is None:
        raise RuntimeError("no file storage is configured: the objects of a deleted account stay")
    removed = await remove_account_objects(storage, arguments.account_id, sorted(UPLOAD_POLICIES))
    logger.info("removed %d objects of a deleted account", removed)


register_task(
    DELETE_ORGANIZATION_OBJECTS,
    delete_organization_objects,
    retries=OBJECT_REMOVAL_RETRIES,
    backoff_base_seconds=5,
)
register_task(
    DELETE_ACCOUNT_OBJECTS,
    delete_account_objects,
    retries=OBJECT_REMOVAL_RETRIES,
    backoff_base_seconds=5,
)
register_task(
    TaskDefinition(name=CLEANUP_STALE_UPLOADS, arguments=TickArguments),
    cleanup,
    periodic_cron=CLEANUP_CRON,
)
register_task(
    TaskDefinition(name=DELETE_MARKED_FILES, arguments=TickArguments),
    delete_marked,
    periodic_cron=DELETE_CRON,
)
register_task(
    TaskDefinition(name=RECONCILE_STORAGE, arguments=TickArguments),
    reconcile,
    periodic_cron=RECONCILE_CRON,
)
register_task(
    TaskDefinition(name=EXPIRE_EXPORTS, arguments=TickArguments),
    expire_export_files,
    periodic_cron=EXPIRE_EXPORTS_CRON,
)
