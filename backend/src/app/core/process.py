"""What every web process of the backend opens when it starts and closes when it stops."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from foundation_auth.passwords import PasswordHashing, create_password_hashing

from app.core.config import Settings
from app.core.database import create_database_engine
from app.core.flags import FLAGS, log_flag_state
from app.core.logs import configure_logging
from app.core.startup import run_startup_checks
from app.core.telemetry import flush_telemetry, instrument_engine, start_telemetry


@asynccontextmanager
async def process_resources(application: FastAPI) -> AsyncIterator[None]:
    """Open the database engine, refuse to start on a wrong or late database, close it after.

    The engine and the password hashing are left on `application.state`. An engine is closed
    even when a check refuses the start.
    """
    settings: Settings = application.state.settings
    configure_logging(settings.log_level)
    log_flag_state(FLAGS, settings.enabled_flags)
    start_telemetry(settings)
    engine = create_database_engine(settings)
    application.state.engine = engine
    try:
        instrument_engine(engine)
        await run_startup_checks(engine)
        # Making it computes one hash, so it runs off the event loop.
        application.state.password_hashing = await asyncio.to_thread(
            create_password_hashing,
            settings.argon2_parameters(),
            settings.argon2_memory_budget_mib,
            settings.argon2_processes,
        )
        yield
    finally:
        try:
            hashing = getattr(application.state, "password_hashing", None)
            if hashing is not None:
                # Waits for the hashes under way, off the event loop.
                await asyncio.to_thread(hashing.shutdown)
            await engine.dispose()
        finally:
            # Network I/O: off the event loop, and bounded (ADR-0009, ADR-0080).
            await asyncio.to_thread(flush_telemetry)


def password_hashing_of(request: Request) -> PasswordHashing:
    """The hashing of this process, made at start and closed with the application."""
    hashing: PasswordHashing = request.app.state.password_hashing
    return hashing
