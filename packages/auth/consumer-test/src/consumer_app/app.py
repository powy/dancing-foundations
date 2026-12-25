"""The consumer's FastAPI application: sign-up, sign-in, sign-out and password reset (ADR-0073).

Each route follows the package's contract: the package's services receive the session of the
route's own transaction and never commit; a password is hashed outside any transaction; a
refusal is answered after the transaction that records it has committed.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from foundation_auth.account_view import read_account_view
from foundation_auth.emails import normalize_email
from foundation_auth.password_policy import password_faults
from foundation_auth.password_reset import (
    PasswordResetAsked,
    PasswordResetCompleted,
    PasswordResetCompletion,
    complete_password_reset,
    request_password_reset,
    reset_link_is_usable,
)
from foundation_auth.passwords import (
    PasswordAccepted,
    PasswordHashing,
    PasswordHashParameters,
    create_password_hashing,
)
from foundation_auth.rate_limit import (
    Limited,
    Operation,
    Policy,
    check_rate_limits,
    quotas_for,
)
from foundation_auth.reauthentication import find_current_session
from foundation_auth.session_store import StartedSession
from foundation_auth.sessions import (
    COOKIE_TRANSPORT,
    SessionCookieSettings,
    SessionLifetimes,
    SessionToken,
    clear_cookie_header,
    cookie_token,
    set_cookie_header,
)
from foundation_auth.sign_in import (
    Occasion,
    OpenSession,
    SignedIn,
    find_local_credential,
    record_sign_in,
    record_sign_in_failed,
    sign_out,
)
from foundation_auth.sign_up import (
    SignUpAsked,
    SignUpCompleted,
    SignUpCompletion,
    complete_sign_up,
    link_is_usable,
    request_sign_up,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from consumer_app.database import unit_of_work
from consumer_app.extension import Extension, create_personal_organization
from consumer_app.ports import MemoryRateLimitStore, OutboxEmails
from consumer_app.tables import organizations

MINIMUM_PASSWORD_LENGTH = 12
LANGUAGE = "en"


@dataclass(frozen=True)
class Settings:
    """What the application is given: where its database is and how its sessions behave."""

    database_url: str
    cookie: SessionCookieSettings = SessionCookieSettings(name="session", secure=False)
    lifetimes: SessionLifetimes = SessionLifetimes(
        absolute=dt.timedelta(hours=8), idle=dt.timedelta(hours=1)
    )
    # Cheap hashes keep the tests fast; the package's defaults are the production ones.
    hashing: PasswordHashParameters = PasswordHashParameters(
        memory_kib=64, time_cost=1, parallelism=1
    )

    # The sign-in limits: the consumer's own store counts them (the third port).
    sign_in_limits: Policy = Policy(
        window_seconds=60, address_max=1000, identifier_max=4, pair_max=4
    )
    rate_limit_secret: bytes = b"consumer-rate-limit-key-0123456789"


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AddressBody(_Body):
    email: str


class SignUpCompleteBody(_Body):
    token: str
    password: str = Field(repr=False)
    # The extra field of the sign-up that the extension receives and stores.
    organization_name: str = Field(min_length=1, max_length=100)


class SignInBody(_Body):
    email: str
    password: str = Field(repr=False)


class ResetCompleteBody(_Body):
    token: str
    password: str = Field(repr=False)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)  # noqa: TID251 - the clock, at the edge


def _refuse(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail=code)


def _engine(request: Request) -> AsyncEngine:
    engine: AsyncEngine = request.app.state.engine
    return engine


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _hashing(request: Request) -> PasswordHashing:
    hashing: PasswordHashing = request.app.state.hashing
    return hashing


def _token_of(request: Request) -> SessionToken | None:
    value = cookie_token(request.headers.get("cookie"), _settings(request).cookie)
    return None if value is None else SessionToken(value, COOKIE_TRANSPORT)


def _address(submitted: str) -> str:
    address = normalize_email(submitted)
    if address is None:
        raise _refuse(422, "invalid_email")
    return address


def _new_password(password: str) -> None:
    if password_faults(password, MINIMUM_PASSWORD_LENGTH):
        raise _refuse(422, "invalid_password")


def _start_cookie(response: Response, settings: Settings, started: StartedSession) -> None:
    max_age = int((started.expires_at - _now()).total_seconds())
    response.headers["Set-Cookie"] = set_cookie_header(
        settings.cookie, started.token.value, max_age
    )


router = APIRouter()
EMAILS = OutboxEmails()


def create_app(settings: Settings, extension: Extension = create_personal_organization) -> FastAPI:
    """Build the application; `extension` is what the application does at sign-up."""
    app = FastAPI()
    app.state.settings = settings
    app.state.extension = extension
    app.state.limits = MemoryRateLimitStore()
    app.state.engine = create_async_engine(settings.database_url)
    app.state.hashing = create_password_hashing(settings.hashing, memory_budget_mib=64, processes=1)
    app.include_router(router)
    return app


@router.post("/auth/sign-up", status_code=202)
async def ask_sign_up(body: AddressBody, request: Request) -> None:
    address = _address(body.email)
    async with unit_of_work(_engine(request)) as session:
        await request_sign_up(
            session, EMAILS, SignUpAsked(address=address, language=LANGUAGE), _now()
        )


@router.post("/auth/sign-up/complete", status_code=201)
async def complete(
    body: SignUpCompleteBody, request: Request, response: Response
) -> dict[str, str]:
    _new_password(body.password)
    async with unit_of_work(_engine(request)) as session:
        unusable = await link_is_usable(session, body.token, _now())
    if unusable is not None:
        raise _refuse(400, "link_not_usable")
    password_hash = await _hashing(request).hash(body.password)

    async def on_account_created(
        session: AsyncSession, account_id: uuid.UUID, now: dt.datetime
    ) -> None:
        del now
        view = await read_account_view(session, account_id)
        assert view is not None  # noqa: S101 - the account was written a statement ago
        await request.app.state.extension(session, account_id, body.organization_name, view.email)

    async with unit_of_work(_engine(request)) as session:
        outcome = await complete_sign_up(
            session,
            SignUpCompletion(token_value=body.token, password_hash=password_hash, request_id=None),
            _now(),
            _settings(request).lifetimes,
            on_account_created,
        )
        if not isinstance(outcome, SignUpCompleted):
            await session.rollback()
    if not isinstance(outcome, SignUpCompleted):
        raise _refuse(400, "link_not_usable")
    _start_cookie(
        response,
        _settings(request),
        StartedSession(token=outcome.session_token, expires_at=outcome.session_expires_at),
    )
    return {"email": outcome.email}


@router.post("/auth/sign-in")
async def sign_in(body: SignInBody, request: Request, response: Response) -> dict[str, str]:
    address = _address(body.email)
    quotas = quotas_for(
        Operation.SIGN_IN,
        _settings(request).sign_in_limits,
        _settings(request).rate_limit_secret,
        None if request.client is None else request.client.host,
        address,
    )
    async with unit_of_work(_engine(request)) as session:
        decision = await check_rate_limits(session, request.app.state.limits, quotas)
        if isinstance(decision, Limited):
            raise _refuse(429, "rate_limited")
        credential = await find_local_credential(session, address)
    if credential is None or not credential.may_sign_in:
        await _hashing(request).check_unknown_account(body.password)
        checked = None
    else:
        checked = await _hashing(request).check(body.password, credential.password_hash)
    occasion = Occasion(now=_now(), request_id=None)
    async with unit_of_work(_engine(request)) as session:
        if credential is not None and isinstance(checked, PasswordAccepted):
            signed_in = await record_sign_in(
                session,
                credential,
                checked.new_hash,
                occasion,
                OpenSession(
                    lifetimes=_settings(request).lifetimes, previous_token=_token_of(request)
                ),
            )
        else:
            await record_sign_in_failed(session, credential, occasion)
            signed_in = None
    if not isinstance(signed_in, SignedIn):
        raise _refuse(401, "sign_in_refused")
    _start_cookie(response, _settings(request), signed_in.started)
    return {"email": address}


@router.post("/auth/sign-out", status_code=204)
async def sign_out_route(request: Request, response: Response) -> None:
    async with unit_of_work(_engine(request)) as session:
        await sign_out(session, _token_of(request), Occasion(now=_now(), request_id=None))
    response.headers["Set-Cookie"] = clear_cookie_header(_settings(request).cookie)


@router.get("/me")
async def me(request: Request) -> dict[str, str | None]:
    async with unit_of_work(_engine(request)) as session:
        current = await find_current_session(
            session, _token_of(request), _now(), _settings(request).lifetimes
        )
        if current is None:
            raise _refuse(401, "unauthenticated")
        view = await read_account_view(session, current.account_id)
        name = await session.scalar(
            select(organizations.c.name).where(organizations.c.account_id == current.account_id)
        )
    assert view is not None  # noqa: S101 - the session joined the account
    return {"email": view.email, "organization": name}


@router.post("/auth/password-reset", status_code=202)
async def ask_reset(body: AddressBody, request: Request) -> None:
    address = _address(body.email)
    async with unit_of_work(_engine(request)) as session:
        await request_password_reset(
            session, EMAILS, PasswordResetAsked(address=address, language=LANGUAGE), _now()
        )


@router.post("/auth/password-reset/complete", status_code=204)
async def complete_reset(body: ResetCompleteBody, request: Request) -> None:
    _new_password(body.password)
    async with unit_of_work(_engine(request)) as session:
        unusable = await reset_link_is_usable(session, body.token, _now())
    if unusable is not None:
        raise _refuse(400, "link_not_usable")
    password_hash = await _hashing(request).hash(body.password)
    async with unit_of_work(_engine(request)) as session:
        outcome = await complete_password_reset(
            session,
            EMAILS,
            PasswordResetCompletion(
                token_value=body.token,
                password_hash=password_hash,
                language=LANGUAGE,
                request_id=None,
            ),
            _now(),
        )
        if not isinstance(outcome, PasswordResetCompleted):
            await session.rollback()
    if not isinstance(outcome, PasswordResetCompleted):
        raise _refuse(400, "link_not_usable")
