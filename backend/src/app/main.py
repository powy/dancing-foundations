"""Assembles the application: its settings, routers and, later, adapters and error handlers."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core import health, readiness
from app.core.config import Environment, Settings, load_settings
from app.core.database import create_database_engine
from app.core.flags import FLAGS, log_flag_state
from app.core.logs import configure_logging
from app.core.readiness import ShutdownFlag
from app.core.request_context import RequestContextMiddleware
from app.core.startup import run_startup_checks
from app.core.telemetry import (
    flush_telemetry,
    instrument_application,
    instrument_engine,
    start_telemetry,
)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Open the database engine, refuse to start on a wrong or late database, close it after.

    This runs when the server starts, never at import (ADR-0029): the OpenAPI schema is
    produced with no database. An engine is closed even when a check refuses the start.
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
        yield
    finally:
        try:
            await engine.dispose()
        finally:
            # Network I/O: off the event loop, and bounded (ADR-0009, ADR-0080).
            await asyncio.to_thread(flush_telemetry)


def create_app(settings: Settings) -> FastAPI:
    # The interactive pages and the schema route are not served in production: they would
    # publish the map of the API. `app.openapi()` still works, which client generation uses.
    is_production = settings.environment is Environment.PRODUCTION
    application = FastAPI(
        title="Application API",
        lifespan=lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
    application.state.settings = settings
    application.state.shutdown_flag = ShutdownFlag()
    application.include_router(health.router)
    application.include_router(readiness.router)
    # The request context goes in first and the tracing last, which makes tracing the outer
    # layer: the request's span is open when the identifier is read.
    application.add_middleware(RequestContextMiddleware)
    instrument_application(application)
    return application


# Importing this module builds the application from the environment and starts nothing:
# the OpenAPI schema is produced from it with no database (ADR-0029).
app = create_app(load_settings())
