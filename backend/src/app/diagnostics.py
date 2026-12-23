"""The health report: `python -m app.diagnostics` (ADR-0074, point 6).

One report of the database, the migrations, the queue, the email outbox, the orphan stored
objects and the most recent failed jobs. Each check is independent and time-limited, so the
report is partial when a part does not answer ("database unavailable; storage reachable"):
a check that fails says only the kind of failure, never an error text, which can hold a
secret. It writes nothing.

Exit code 0 when no check failed (a `warning` is a thing to look at, such as a failed job), 1 when
one failed, 2 on a wrong argument. `--json` prints
`{"ok", "environment", "checks": [{"name", "status", "detail", "data"}]}`, a status being `ok`,
`warning`, `failed` or `skipped` (nothing to check: no storage is configured).
"""

import argparse
import asyncio
import datetime as dt
import json
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.config import Settings, invalid_setting_names, load_settings
from app.core.database import (
    DatabaseNotConfiguredError,
    create_database_engine,
    create_session_factory,
)
from app.core.logs import configure_logging
from app.core.startup import (
    PROJECT_NAME,
    Refuse,
    Start,
    StartWithWarning,
    decide_start,
    load_code_series,
    read_database_state,
)
from app.core.unit_of_work import unit_of_work
from app.platform.email.api import outbox_backlog
from app.platform.files.api import create_storage, reconcile_storage
from app.platform.tasks.api import list_jobs, queue_figures

CHECK_TIMEOUT_SECONDS = 5.0
STORAGE_TIMEOUT_SECONDS = 30.0
RECENT_FAILURES = 5
FAILED_EXIT_CODE = 1
Status = Literal["ok", "warning", "failed", "skipped"]


@dataclass(frozen=True)
class Check:
    """What one check found: a status, a sentence, and the figures behind it."""

    name: str
    status: Status
    detail: str
    data: dict[str, Any] = field(default_factory=dict)


async def _attempt(name: str, limit_seconds: float, check: Callable[[], Awaitable[Check]]) -> Check:  # noqa: ASYNC109 - the time limit is a value of this report, not a cancel scope of the caller
    """Run one check within its limit; a failure is the check's result, never a crash."""
    try:
        async with asyncio.timeout(limit_seconds):
            return await check()
    except TimeoutError:
        return Check(name, "failed", f"no answer within {limit_seconds:g} s")
    except Exception as error:  # noqa: BLE001 - a report keeps going: it says the kind of failure
        return Check(name, "failed", f"{type(error).__name__}")


def _age_seconds(since: dt.datetime | None, now: dt.datetime) -> float | None:
    return None if since is None else max(0.0, round((now - since).total_seconds(), 1))


async def check_database(engine: AsyncEngine) -> Check:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    return Check("database", "ok", "answers")


async def check_migrations(engine: AsyncEngine) -> Check:
    state = await read_database_state(engine)
    series = await asyncio.to_thread(load_code_series)
    decision = decide_start(series, state, PROJECT_NAME)
    match decision:
        case Start():
            return Check("migrations", "ok", "the database is at the code's latest revisions")
        case StartWithWarning(reason=reason):
            return Check("migrations", "warning", reason)
        case Refuse(reason=reason):
            return Check("migrations", "failed", reason)


async def check_queue(engine: AsyncEngine, now: dt.datetime) -> Check:
    async with unit_of_work(engine) as session:
        figures = await queue_figures(session)
    data = {
        "pending": figures.pending,
        "running": figures.running,
        "failed": figures.failed,
        "stalled": figures.stalled,
        "oldest_pending_age_seconds": _age_seconds(figures.oldest_pending_at, now),
    }
    needs_a_look = figures.failed > 0 or figures.stalled > 0
    detail = (
        f"{figures.pending} pending, {figures.running} running, "
        f"{figures.failed} failed, {figures.stalled} stalled"
    )
    return Check("queue", "warning" if needs_a_look else "ok", detail, data)


async def check_outbox(engine: AsyncEngine, now: dt.datetime) -> Check:
    async with unit_of_work(engine) as session:
        backlog = await outbox_backlog(session)
    age = _age_seconds(backlog.oldest_queued_at, now)
    return Check(
        "email_outbox",
        "ok",
        f"{backlog.queued} queued",
        {"queued": backlog.queued, "oldest_queued_age_seconds": age},
    )


async def check_orphans(engine: AsyncEngine, settings: Settings, now: dt.datetime) -> Check:
    storage = create_storage(settings)
    if storage is None:
        return Check("orphan_objects", "skipped", "no storage is configured")
    report = await reconcile_storage(create_session_factory(engine), storage, now=now)
    data = {
        "scanned": report.scanned,
        "orphans": report.orphans,
        "oldest_orphan_age_seconds": _age_seconds(report.oldest_orphan_at, now),
    }
    status: Status = "warning" if report.orphans else "ok"
    return Check("orphan_objects", status, f"{report.orphans} orphans in {report.scanned}", data)


async def check_recent_failures(engine: AsyncEngine) -> Check:
    """The latest failed jobs by identifier and task: a name to look at, never a payload."""
    async with unit_of_work(engine) as session:
        jobs = await list_jobs(session, failed=True, stalled=False, limit=RECENT_FAILURES)
    recent = [{"id": job.view.id, "task": job.task} for job in jobs]
    return Check(
        "recent_failures",
        "warning" if recent else "ok",
        f"{len(recent)} recent failed jobs" if recent else "no failed job",
        {"jobs": recent},
    )


async def build_report(engine: AsyncEngine, settings: Settings) -> tuple[Check, ...]:
    """Every check, each on its own, in a fixed order."""
    now = utc_now()
    return (
        await _attempt("database", CHECK_TIMEOUT_SECONDS, lambda: check_database(engine)),
        await _attempt("migrations", CHECK_TIMEOUT_SECONDS, lambda: check_migrations(engine)),
        await _attempt("queue", CHECK_TIMEOUT_SECONDS, lambda: check_queue(engine, now)),
        await _attempt("email_outbox", CHECK_TIMEOUT_SECONDS, lambda: check_outbox(engine, now)),
        await _attempt(
            "orphan_objects", STORAGE_TIMEOUT_SECONDS, lambda: check_orphans(engine, settings, now)
        ),
        await _attempt(
            "recent_failures", CHECK_TIMEOUT_SECONDS, lambda: check_recent_failures(engine)
        ),
    )


def parse_arguments(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.diagnostics",
        description="One health report: database, migrations, queue, outbox, orphan objects.",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    return parser.parse_args(arguments)


def render(settings: Settings, checks: Sequence[Check], *, as_json: bool) -> str:
    ok = all(check.status != "failed" for check in checks)
    if as_json:
        document = {
            "ok": ok,
            "environment": settings.environment.value,
            "checks": [asdict(check) for check in checks],
        }
        return json.dumps(document) + "\n"
    lines = [f"environment: {settings.environment.value}"]
    lines += [f"{check.status:<8}{check.name}: {check.detail}" for check in checks]
    return "\n".join(lines) + "\n"


async def run(settings: Settings, *, as_json: bool) -> int:
    try:
        engine = create_database_engine(settings)
    except DatabaseNotConfiguredError:
        # Still a report: every check that needs the database says it failed.
        checks = tuple(
            Check(name, "failed", "APP_DATABASE_URL is not set")
            for name in (
                "database",
                "migrations",
                "queue",
                "email_outbox",
                "orphan_objects",
                "recent_failures",
            )
        )
        sys.stdout.write(render(settings, checks, as_json=as_json))
        return FAILED_EXIT_CODE
    try:
        checks = await build_report(engine, settings)
    finally:
        await engine.dispose()
    sys.stdout.write(render(settings, checks, as_json=as_json))
    return FAILED_EXIT_CODE if any(check.status == "failed" for check in checks) else 0


def main(arguments: Sequence[str] | None = None) -> None:
    parsed = parse_arguments(arguments)
    try:
        settings = load_settings()
    except ValidationError as error:
        message = f"the settings are invalid: {', '.join(invalid_setting_names(error))}"
        sys.stdout.write(
            json.dumps({"ok": False, "error": message}) + "\n" if parsed.json else message + "\n"
        )
        sys.exit(FAILED_EXIT_CODE)
    configure_logging(settings.log_level)
    sys.exit(asyncio.run(run(settings, as_json=parsed.json)))


if __name__ == "__main__":
    main()
