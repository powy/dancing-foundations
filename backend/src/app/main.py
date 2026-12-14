"""Assembles the application: its settings, routers and, later, adapters and error handlers."""

from fastapi import FastAPI

from app.core import health
from app.core.config import Environment, Settings, load_settings


def create_app(settings: Settings) -> FastAPI:
    # The interactive pages and the schema route are not served in production: they would
    # publish the map of the API. `app.openapi()` still works, which client generation uses.
    is_production = settings.environment is Environment.PRODUCTION
    application = FastAPI(
        title="Application API",
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
    application.state.settings = settings
    application.include_router(health.router)
    return application


# Importing this module builds the application from the environment and starts nothing:
# the OpenAPI schema is produced from it with no database (ADR-0029).
app = create_app(load_settings())
