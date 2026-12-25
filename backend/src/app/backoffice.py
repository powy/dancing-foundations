"""Assembles the backoffice's application: the operators' API, apart from the public one (ADR-0114).

It is another application of the same code, run by a process of its own and never mounted on the
public one, which serves no operator route. It holds the operators' routes under `/api/operator`
and the health addresses. The health addresses are left out of its document, which describes
the operators' API (`contract/openapi-operator.json`).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core import health, readiness
from app.core.config import Settings, load_settings
from app.core.contract_route import ContractRoute
from app.core.openapi_names import operation_identifier
from app.core.problem_handlers import install_problem_handlers
from app.core.problem_openapi import install_problem_openapi
from app.core.process import process_resources
from app.core.readiness import ShutdownFlag
from app.core.request_context import RequestContextMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.session_guard import SessionGuardMiddleware
from app.core.startup import StartupRefusedError
from app.core.telemetry import instrument_application
from app.platform.operators import api as operators


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Open what the process needs. Without the key of the authenticator secrets it does not start:
    no operator could enroll (`CASE-OPS-010`)."""
    settings: Settings = application.state.settings
    if settings.operator_totp_key_bytes() is None:
        raise StartupRefusedError(
            "APP_OPERATOR_TOTP_KEY is not set: the backoffice encrypts the operators'"
            " authenticator secrets with it"
        )
    async with process_resources(application):
        yield


def create_backoffice_app(settings: Settings) -> FastAPI:
    application = FastAPI(
        title="Operator API",
        generate_unique_id_function=operation_identifier,
        lifespan=lifespan,
        # The document is the committed file: no address of this process serves it.
        openapi_url=None,
    )
    application.router.route_class = ContractRoute
    application.state.settings = settings
    application.state.shutdown_flag = ShutdownFlag()
    install_problem_handlers(application)
    install_problem_openapi(application)
    application.include_router(health.router, include_in_schema=False)
    application.include_router(readiness.router, include_in_schema=False)
    application.include_router(operators.auth_router)
    application.include_router(operators.sign_in_router)
    application.include_router(operators.fresh_proof_router)
    application.include_router(operators.factor_router)
    application.include_router(operators.own_access_router)
    application.add_middleware(
        SessionGuardMiddleware,
        cookies=(
            operators.operator_session_cookie(settings),
            operators.pending_sign_in_cookie(settings),
            operators.enrollment_cookie(settings),
        ),
    )
    application.add_middleware(SecurityHeadersMiddleware, documentation_paths=frozenset())
    application.add_middleware(RequestContextMiddleware)
    instrument_application(application)
    return application


# Built from the environment at import and started by nothing here, like `app.main` (ADR-0029).
app = create_backoffice_app(load_settings())
