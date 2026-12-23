"""The file command: count the orphan objects of the storage, deleting nothing (ADR-0059, ADR-0074).

The command that deletes orphan objects, after showing their number and dates and asking for
confirmation, is not built yet: the count shows whether there is anything to look at.
"""

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.database import create_session_factory
from app.operations.result import DONE_EXIT_CODE, CommandResult, instant_text, refused
from app.platform.files.api import create_storage, reconcile_storage


async def reconcile(engine: AsyncEngine, settings: Settings) -> CommandResult:
    """List the objects and count those no row names; the same count the scheduled task logs."""
    storage = create_storage(settings)
    if storage is None:
        return refused(
            "no storage is configured (APP_STORAGE_DIRECTORY, APP_STORAGE_SIGNING_SECRET)"
        )
    report = await reconcile_storage(create_session_factory(engine), storage, now=utc_now())
    document = {
        "ok": True,
        "scanned": report.scanned,
        "orphans": report.orphans,
        "too_recent": report.too_recent,
        "oldest_orphan_at": report.oldest_orphan_at,
    }
    line = (
        f"scanned {report.scanned} objects: {report.orphans} orphans "
        f"(oldest {instant_text(report.oldest_orphan_at)}), {report.too_recent} too recent to count"
    )
    return CommandResult(DONE_EXIT_CODE, document, (line,))
