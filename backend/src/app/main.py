"""Assembles the application: its settings, routers and, later, adapters and error handlers."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from foundation_auth.passwords import create_password_hashing

from app.core import health, public_config, readiness
from app.core.clock import utc_now
from app.core.config import Environment, Settings, load_settings
from app.core.contract_route import ContractRoute
from app.core.database import create_database_engine
from app.core.flags import FLAGS, log_flag_state
from app.core.frontend import create_frontend_router
from app.core.logs import configure_logging
from app.core.openapi_names import operation_identifier
from app.core.problem_handlers import install_problem_handlers
from app.core.problem_openapi import install_problem_openapi
from app.core.readiness import ShutdownFlag
from app.core.request_context import RequestContextMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.session_guard import SessionGuardMiddleware
from app.core.startup import run_startup_checks
from app.core.storage import LocalFileStorage
from app.core.telemetry import (
    flush_telemetry,
    instrument_application,
    instrument_engine,
    start_telemetry,
)
from app.features.items import router as items_router
from app.features.items import service as items_service
from app.platform.accounts import api as accounts
from app.platform.files import api as files
from app.platform.organizations import api as organizations


def create_oidc(settings: Settings) -> accounts.OidcAdapter:
    """The adapter of the configured provider; it returns to the public address (ADR-0017)."""
    assert settings.oidc_issuer is not None  # noqa: S101 - `oidc_is_configured` was checked
    assert settings.oidc_client_id is not None  # noqa: S101
    assert settings.oidc_client_secret is not None  # noqa: S101
    return accounts.create_oidc_adapter(
        issuer=settings.oidc_issuer,
        client_id=settings.oidc_client_id,
        client_secret=settings.oidc_client_secret.get_secret_value(),
        redirect_uri=f"{settings.public_url}/api/auth/oidc/callback",
        timeout_seconds=settings.oidc_timeout_seconds,
    )


def create_storage(settings: Settings) -> LocalFileStorage | None:
    """The file storage the settings name, or `None` when none is set: the file routes then answer 503.

    Only the local disk is chosen by settings so far; the S3 implementation exists and waits for
    its own settings (ADR-0057).
    """
    secret = settings.storage_signing_secret_bytes()
    if settings.storage_directory is None or secret is None:
        return None
    return LocalFileStorage(
        settings.storage_directory,
        secret,
        f"{settings.public_url or ''}{files.STORAGE_PATH}",
        utc_now,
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
    application.state.storage = create_storage(settings)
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
        # The provider's adapter, with its one HTTP client, exists only when one is configured.
        if settings.oidc_is_configured():
            application.state.oidc = create_oidc(settings)
        yield
    finally:
        try:
            hashing = getattr(application.state, "password_hashing", None)
            if hashing is not None:
                # Waits for the hashes under way, off the event loop.
                await asyncio.to_thread(hashing.shutdown)
            await engine.dispose()
            oidc = getattr(application.state, "oidc", None)
            if oidc is not None:
                await oidc.close()
        finally:
            # Network I/O: off the event loop, and bounded (ADR-0009, ADR-0080).
            await asyncio.to_thread(flush_telemetry)


def create_app(settings: Settings) -> FastAPI:
    # The interactive pages and the schema route are not served in production: they would
    # publish the map of the API. `app.openapi()` still works, which client generation uses.
    is_production = settings.environment is Environment.PRODUCTION
    # The interactive pages: they alone get the looser policy of `security_headers`.
    documentation = frozenset() if is_production else frozenset({"/docs", "/redoc"})
    application = FastAPI(
        title="Application API",
        generate_unique_id_function=operation_identifier,
        lifespan=lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
    # A route added straight to the application refuses what the contract refuses too.
    application.router.route_class = ContractRoute
    application.state.settings = settings
    application.state.shutdown_flag = ShutdownFlag()
    install_problem_handlers(application)
    install_problem_openapi(application)
    application.include_router(health.router)
    application.include_router(readiness.router)
    application.include_router(public_config.router)
    application.include_router(accounts.router)
    application.include_router(accounts.sign_in_router)
    application.include_router(accounts.oidc_router)
    application.include_router(accounts.reset_router)
    application.include_router(accounts.reauthentication_router)
    application.include_router(accounts.email_change_router)
    application.include_router(accounts.sign_out_everywhere_router)
    application.include_router(accounts.settings_router)
    application.include_router(accounts.account_router)
    application.include_router(organizations.router)
    application.include_router(organizations.invitation_router)
    application.include_router(organizations.activity_router)
    application.include_router(files.router)
    application.include_router(files.storage_router)
    application.include_router(items_router.router)
    # What the features hold for an organization, deleted before the organization (C11): the
    # platform module that deletes it cannot import a feature, so the application hands them over.
    cleanups: tuple[organizations.OrganizationCleanup, ...] = (
        items_service.delete_items_of_organization,
        files.delete_files_of_organization,
    )
    application.state.organization_cleanups = cleanups
    # The frontend's router answers every address no other route took: it goes after all of them.
    if settings.frontend_directory is not None:
        application.include_router(
            create_frontend_router(
                settings.frontend_directory,
                frozenset(
                    {"healthz", "readyz", "openapi.json", *(p.lstrip("/") for p in documentation)}
                ),
            )
        )
    # Inside the request context and the security headers, which both apply to a refusal too.
    application.add_middleware(SessionGuardMiddleware, cookie=settings.session_cookie())
    application.add_middleware(SecurityHeadersMiddleware, documentation_paths=documentation)
    # The request context goes in first and the tracing last, which makes tracing the outer
    # layer: the request's span is open when the identifier is read.
    application.add_middleware(RequestContextMiddleware)
    instrument_application(application)
    return application


# Importing this module builds the application from the environment and starts nothing:
# the OpenAPI schema is produced from it with no database (ADR-0029).
app = create_app(load_settings())
