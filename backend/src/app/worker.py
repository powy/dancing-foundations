"""The worker's entry point: `python -m app.worker` (ADR-0080, ADR-0035).

It runs the same checks as the API before it takes a job: its settings, then the database's
identity and schema (`run_startup_checks`), which refuse a wrong database or one that is
behind the code. Procrastinate then answers the stop signal in ADR-0080's order (point 7): it
stops fetching jobs and lets the running ones finish within `APP_SHUTDOWN_TIMEOUT_SECONDS`,
then asks them to abort. The engine of the checks is closed before the first job, the worker's
own pool after the last one, and the telemetry is sent last.

There is no draining delay: no load balancer routes to a worker. One process per container.
"""

import asyncio
import logging
import sys

from app.core.config import Settings, load_settings
from app.core.database import DatabaseNotConfiguredError, create_database_engine
from app.core.flags import FLAGS, log_flag_state
from app.core.logs import configure_logging
from app.core.startup import StartupRefusedError, run_startup_checks
from app.core.telemetry import flush_telemetry, start_telemetry
from app.platform.email import api as email_api  # noqa: F401 - registers the email sending task
from app.platform.files import api as files_api  # noqa: F401 - registers the file consistency tasks
from app.platform.tasks.api import run_worker
from app.platform.webhooks import api as webhooks_api  # noqa: F401 - registers the event processing task
from app.workflows import (  # noqa: F401 - register the tasks of the workflows
    account_deletion,
    data_export,
    inactive_accounts,
)

logger = logging.getLogger(__name__)

REFUSED_EXIT_CODE = 1


async def check_then_work(settings: Settings) -> None:
    """Refuse a wrong or late database (raise), else work until a stop signal has been answered."""
    engine = create_database_engine(settings)
    try:
        await run_startup_checks(engine)
    finally:
        # The checks are the engine's only use: the worker has its own pool, so none stays open.
        await engine.dispose()
    assert settings.database_url is not None  # noqa: S101 - `create_database_engine` refused None
    await run_worker(
        settings.database_url.get_secret_value(),
        shutdown_graceful_timeout=settings.shutdown_timeout_seconds,
    )


async def run(settings: Settings) -> None:
    configure_logging(settings.log_level)
    log_flag_state(FLAGS, settings.enabled_flags)
    start_telemetry(settings)
    try:
        await check_then_work(settings)
    finally:
        # Network I/O: off the event loop, and bounded (ADR-0009, ADR-0080).
        await asyncio.to_thread(flush_telemetry)


def main() -> None:
    try:
        asyncio.run(run(load_settings()))
    except (StartupRefusedError, DatabaseNotConfiguredError) as error:
        # A refusal is an outcome the operator reads: one line, then a failing exit code.
        logger.error("the worker refuses to start: %s", error)  # noqa: TRY400
        sys.exit(REFUSED_EXIT_CODE)


if __name__ == "__main__":
    main()
