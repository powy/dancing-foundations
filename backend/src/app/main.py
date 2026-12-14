"""Assembles the application: its settings, routers and, later, adapters and error handlers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core import health, readiness
from app.core.config import Environment, Settings, load_settings
from app.core.database import create_database_engine
from app.core.readiness import ShutdownFlag
from app.core.startup import run_startup_checks


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Open the database engine, refuse to start on a wrong or late database, close it after.

    This runs when the server starts, never at import (ADR-0029): the OpenAPI schema is
    produced with no database. An engine is closed even when a check refuses the start.
    """
    engine = create_database_engine(application.state.settings)
    application.state.engine = engine
    try:
        await run_startup_checks(engine)
        yield
    finally:
        await engine.dispose()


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
    return application


# Importing this module builds the application from the environment and starts nothing:
# the OpenAPI schema is produced from it with no database (ADR-0029).
app = create_app(load_settings())
