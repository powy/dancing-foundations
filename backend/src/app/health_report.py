"""The health report: `python -m app.health_report` (ADR-0074, ADR-0059).

Each check is independent and time-limited, so the report can be partial ("database unavailable;
orphan objects counted"). It carries the number of stored objects no row names, the one the
reconciliation of ADR-0059 counts: the command runs that same count, which deletes nothing.

Exit code 0 when every check passed, 1 when one failed. `--json` prints one object:
`{"ok", "checks": [{"name", "ok", "detail", "value"}]}`.
"""

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.config import Settings, load_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.logs import configure_logging
from app.core.readiness import database_answers
from app.core.storage import FileStorage
from app.platform.files.api import create_storage, reconcile_storage

logger = logging.getLogger(__name__)

CHECK_TIMEOUT_SECONDS = 120.0
FAILED_EXIT_CODE = 1


@dataclass(frozen=True)
class Check:
    """One thing the report looked at: whether it could be read, in words, and the number if any."""

    name: str
    ok: bool
    detail: str
    value: int | None = None


@dataclass(frozen=True)
class HealthReport:
    checks: tuple[Check, ...]

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)


async def check_database(engine: AsyncEngine, settings: Settings) -> Check:
    answers = await database_answers(engine, settings.readiness_timeout_seconds)
    return Check("database", answers, "answers" if answers else "does not answer")


async def check_orphan_objects(engine: AsyncEngine, storage: FileStorage | None) -> Check:
    """The objects no row names, as the reconciliation counts them; `value` is that number.

    No storage configured is a legal state (the file routes answer 503): nothing to count, not a failure.
    """
    if storage is None:
        return Check("orphan_objects", ok=True, detail="no file storage is configured")
    report = await reconcile_storage(create_session_factory(engine), storage, now=utc_now())
    detail = f"{report.scanned} objects scanned, {report.too_recent} too recent to count"
    return Check("orphan_objects", ok=True, detail=detail, value=report.orphans)


async def attempt(name: str, action: Callable[[], Awaitable[Check]]) -> Check:
    """Run one check; any failure is that check's result, never a crash of the command."""
    try:
        async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
            return await action()
    except Exception as error:  # noqa: BLE001 - a report says what could not be read, whatever it is
        # The class only: the message may carry connection details (ADR-0050).
        logger.warning("health report: %s failed (%s)", name, type(error).__name__)
        return Check(name, ok=False, detail=f"could not be read ({type(error).__name__})")


async def build_report(settings: Settings) -> HealthReport:
    """Every check on its own: one that cannot even start (no database address, a wrong storage) is its own failed line."""

    async def database() -> Check:
        engine = create_database_engine(settings)
        try:
            return await check_database(engine, settings)
        finally:
            await engine.dispose()

    async def orphan_objects() -> Check:
        storage = create_storage(settings)
        engine = create_database_engine(settings)
        try:
            return await check_orphan_objects(engine, storage)
        finally:
            await engine.dispose()

    checks = (await attempt("database", database), await attempt("orphan_objects", orphan_objects))
    return HealthReport(checks)


def render(report: HealthReport, *, as_json: bool) -> str:
    """The report as one JSON object, or one line per check for a person."""
    if as_json:
        return json.dumps({"ok": report.ok, "checks": [asdict(check) for check in report.checks]})
    lines = [
        f"{'ok  ' if check.ok else 'FAIL'} {check.name}: {check.detail}"
        + ("" if check.value is None else f" ({check.value})")
        for check in report.checks
    ]
    return "\n".join([*lines, "healthy" if report.ok else "NOT healthy"])


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="health_report", description="Report the health of what the application depends on."
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    return parser.parse_args(argv)


async def run(*, as_json: bool) -> int:
    settings = load_settings()
    configure_logging(settings.log_level)
    report = await build_report(settings)
    print(render(report, as_json=as_json))  # noqa: T201 - the command's output
    return 0 if report.ok else FAILED_EXIT_CODE


def main(argv: Sequence[str] | None = None) -> None:
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    sys.exit(asyncio.run(run(as_json=arguments.json)))


if __name__ == "__main__":
    main()
