"""The application's settings, read once at start into a typed, immutable value (ADR-0047)."""

import base64
import os
import re
from collections.abc import Mapping
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self, assert_never
from urllib.parse import SplitResult, urlsplit

from foundation_auth.password_policy import DEFAULT_MINIMUM_LENGTH
from foundation_auth.passwords import (
    DEFAULT_MEMORY_BUDGET_MIB,
    DEFAULT_MEMORY_KIB,
    DEFAULT_PARALLELISM,
    DEFAULT_PROCESSES,
    DEFAULT_TIME_COST,
    PasswordHashParameters,
)
from foundation_auth.rate_limit import ClientOperation, EmailChangePolicy, Operation, Policy
from foundation_auth.second_factor import TOTP_ENCRYPTION_KEY_BYTES, read_totp_secret
from foundation_auth.sessions import (
    BEARER_TRANSPORT,
    COOKIE_TRANSPORT,
    DEFAULT_ABSOLUTE_LIFETIME_SECONDS,
    DEFAULT_BEARER_ABSOLUTE_LIFETIME_SECONDS,
    DEFAULT_BEARER_IDLE_LIFETIME_SECONDS,
    DEFAULT_IDLE_LIFETIME_SECONDS,
    DEFAULT_REAUTHENTICATION_MAX_AGE_SECONDS,
    PRODUCTION_COOKIE_NAME,
    SessionCookieSettings,
    SessionLifetimes,
    Transport,
    is_production_cookie,
)
from pydantic import (
    BeforeValidator,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveFloat,
    PositiveInt,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.flags import FLAGS, resolve_enabled_flags
from app.core.pagination import DEFAULT_PAGE_SIZE
from app.core.webhook_signature import decode_webhook_secret

MIN_RATE_LIMIT_SECRET_LENGTH = 16
SETTING_NAME = re.compile(r"[A-Z][A-Z0-9_]*[A-Z0-9]")
LOCALE_FORMAT = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")


def parse_locales(value: str) -> tuple[str, ...]:
    """Split `en, fr` into its codes; an empty piece (`en,,fr`) is kept so the check refuses it."""
    return tuple(piece.strip() for piece in value.split(",")) if value.strip() else ()


def strict_boolean(value: object) -> object:
    """`true`, `false`, `1` or `0` and nothing else (contract/settings.md): no `yes` or `on`."""
    if isinstance(value, str) and value.lower() not in {"true", "false", "1", "0"}:
        message = "must be true, false, 1 or 0"
        raise ValueError(message)
    return value


def _has_a_valid_port(parts: SplitResult) -> bool:
    """Whether the address has no port or a real one: `urlsplit` checks it only when it is read."""
    try:
        return parts.port is None or parts.port > 0
    except ValueError:
        return False


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Values come from `APP_*` environment variables; a missing one takes the default here.

    Defaults are the safest reading: a process started with no configuration is a
    production one, and no database credential is guessed. Development and tests say so
    explicitly.
    """

    model_config = SettingsConfigDict(
        env_prefix="APP_", frozen=True, hide_input_in_errors=True, populate_by_name=True
    )

    environment: Environment = Environment.PRODUCTION

    # The API connects as the application role; only the migration step holds the owner
    # role's URL (ADR-0081). Neither is needed to import the application (ADR-0029).
    database_url: SecretStr | None = None
    migration_database_url: SecretStr | None = None
    # The role the migrations grant rights to, which they cannot read from a URL they do not
    # hold (ADR-0081).
    database_application_role: str | None = None

    # Explicit pool settings (ADR-0009): a request waiting for a connection fails after
    # `database_pool_timeout_seconds` instead of showing as unexplained latency. SQLAlchemy
    # reads a size of 0 and an overflow of -1 as "no limit", so the types refuse them.
    database_pool_size: PositiveInt = 10
    database_max_overflow: NonNegativeInt = 5
    database_pool_timeout_seconds: PositiveFloat = 5.0
    # A connection older than this is replaced, so one dropped by a firewall or a
    # restarted server is not handed out.
    database_pool_recycle_seconds: PositiveInt = 1800

    # `/readyz` waits this long for the database (ADR-0080: one to two seconds), so a slow
    # database fails the probe instead of hanging it.
    readiness_timeout_seconds: PositiveFloat = 1.5

    # Where the production entry point listens. One process per container (ADR-0087).
    host: str = "127.0.0.1"
    port: PositiveInt = 8000
    # Proxy headers are trusted only from these addresses, comma-separated (ADR-0087).
    trusted_proxy_addresses: str = "127.0.0.1,::1"
    # Shorter than the proxy's own idle timeout, so the proxy never reuses a connection the
    # server is closing (ADR-0087).
    keep_alive_timeout_seconds: PositiveInt = 5

    # The stop sequence (ADR-0080): `/readyz` fails, the process waits `shutdown_drain_seconds`
    # so the load balancer sees it, then requests in progress have `shutdown_timeout_seconds`
    # to finish. Both together stay below the platform's grace period, which leaves room to
    # close the database pool.
    shutdown_drain_seconds: NonNegativeFloat = 5.0
    shutdown_timeout_seconds: PositiveInt = 15
    platform_grace_period_seconds: PositiveInt = 30

    # The release flags that are on (ADR-0089). Each flag has its own `FLAG_<NAME>`, resolved by
    # `load_settings`, which overwrites this field: do not set it from the environment.
    enabled_flags: frozenset[str] = frozenset()

    # The languages offered, comma-separated, English by default (ADR-0076). It is the variable
    # the frontend's build reads too, so both sides name the same languages.
    enabled_locales: Annotated[tuple[str, ...], NoDecode] = Field(
        default=("en",), validation_alias="ENABLED_LOCALES"
    )

    # The SMTP server the emails go to (ADR-0020, ADR-0041): Mailpit in development and CI. Unset,
    # no email can be sent: the sending task fails and is retried, never dropped.
    email_smtp_host: str | None = None
    email_smtp_port: PositiveInt = 1025
    email_smtp_timeout_seconds: PositiveFloat = 10.0
    email_from_address: str = "noreply@localhost"
    # Which adapter sends the emails (ADR-0041): `smtp` (Mailpit in development and CI, never in
    # production) or `resend`, the production provider, which needs its key. The key is never
    # logged. The address of the API is a setting so that a test can point it at a local fake.
    email_provider: Literal["smtp", "resend"] = "smtp"
    email_resend_api_key: Annotated[SecretStr | None, Field(repr=False)] = None
    email_resend_base_url: str = "https://api.resend.com"
    email_resend_timeout_seconds: Annotated[float, Field(gt=0, le=60.0)] = 10.0
    # The signing secrets of the provider's delivery events (ADR-0066), separated by commas so a
    # secret can be rotated with both accepted for a while. Unset, the route of the provider's
    # events answers `404`. Never logged.
    email_resend_webhook_secrets: Annotated[SecretStr | None, Field(repr=False)] = None

    # Argon2id (ADR-0019): OWASP's minimum configuration until the benchmark on the target machine
    # says otherwise. The memory budget, divided by the memory of one hash and by the number of
    # processes that hash, is how many hashes one process computes at once.
    argon2_memory_kib: PositiveInt = DEFAULT_MEMORY_KIB
    argon2_time_cost: PositiveInt = DEFAULT_TIME_COST
    argon2_parallelism: PositiveInt = DEFAULT_PARALLELISM
    argon2_memory_budget_mib: PositiveInt = DEFAULT_MEMORY_BUDGET_MIB
    argon2_processes: PositiveInt = DEFAULT_PROCESSES

    # The session cookie and the lifetimes of a cookie session (ADR-0018). The defaults are
    # production's: `__Host-session`, `Secure`. Development and tests set a plain name and no `Secure`, since
    # WebKit refuses a `Secure` cookie on `http://localhost`; production refuses to start with
    # anything else (`_session_cookie_is_valid`).
    session_cookie_name: str = PRODUCTION_COOKIE_NAME
    session_cookie_secure: Annotated[bool, BeforeValidator(strict_boolean)] = True
    session_absolute_lifetime_seconds: PositiveInt = DEFAULT_ABSOLUTE_LIFETIME_SECONDS
    session_idle_lifetime_seconds: PositiveInt = DEFAULT_IDLE_LIFETIME_SECONDS
    # Whether a client that is not a browser can sign in, receive its session's token in the answer
    # and send it in the `Authorization` header. Off, the bearer routes answer 404 and the tokens
    # already issued are refused (ADR-0107).
    bearer_sessions_enabled: Annotated[bool, BeforeValidator(strict_boolean)] = False
    # A bearer session has its own lifetimes: a phone is not signed out like a browser.
    bearer_session_absolute_lifetime_seconds: PositiveInt = DEFAULT_BEARER_ABSOLUTE_LIFETIME_SECONDS
    bearer_session_idle_lifetime_seconds: PositiveInt = DEFAULT_BEARER_IDLE_LIFETIME_SECONDS
    # How recent a sign-in or a re-authentication must be for a sensitive change (ADR-0070).
    reauthentication_max_age_seconds: PositiveInt = DEFAULT_REAUTHENTICATION_MAX_AGE_SECONDS

    # Sign-up (C02, C09). The address people use, with no path: the base of the links in emails,
    # which no request can supply. Unset, no sign-up email can be made and sign-up answers 503.
    public_url: str | None = None
    # The backoffice's address, never the public one (ADR-0114): the base of the link an invited
    # operator receives. Unset, no operator can be invited.
    backoffice_url: str | None = None
    # An authenticator secret known to all, so that a test computes the codes without a phone:
    # development and tests only, a production start refuses it (BKO-D43).
    # `operators totp-code` and an operator's enrollment read it.
    operator_fixed_totp_secret: Annotated[SecretStr | None, Field(repr=False)] = None
    # Encrypts the operators' authenticator secrets, never stored with them (ADR-0116): 32 bytes in
    # base64. The backoffice refuses to start in production without it; development and tests use
    # a fixed value of their own (`operator_totp_key_bytes`).
    operator_totp_key: Annotated[SecretStr | None, Field(repr=False)] = None
    # An operator's session: 30 minutes idle, 12 hours in all, which a deployment can only shorten
    # (ADR-0116, rule 10). No shorter than five minutes: the last use is written a minute late.
    operator_session_idle_lifetime_seconds: Annotated[int, Field(ge=300, le=1800)] = 1800
    operator_session_absolute_lifetime_seconds: Annotated[int, Field(ge=300, le=43200)] = 43200
    application_name: Annotated[str, Field(min_length=1, max_length=100)] = "Application"
    sign_up_link_lifetime_seconds: PositiveInt = 24 * 3600
    # The link of a password reset is short-lived (C02: for example 30 minutes).
    reset_link_lifetime_seconds: PositiveInt = 30 * 60
    # The link of an email change, sent to the new address, is as short-lived as a reset's.
    email_change_link_lifetime_seconds: PositiveInt = 30 * 60
    # The code emailed to re-authenticate an account with no password (ADR-0070).
    reauthentication_code_lifetime_seconds: PositiveInt = 10 * 60
    # The link of an invitation to an organization (C11: for example 7 days). It needs `public_url`.
    invitation_lifetime_seconds: PositiveInt = 7 * 24 * 3600
    # How many team organizations one account may belong to, the ones it created and the ones it
    # joined (C11); the personal organization does not count.
    max_organizations_per_account: Annotated[int, Field(ge=1, le=1000)] = 20
    # Kept out of the representation: a setting named for passwords never shows (ADR-0050).
    password_minimum_length: Annotated[int, Field(ge=8, le=128, repr=False)] = (
        DEFAULT_MINIMUM_LENGTH
    )
    # The version of the terms of use people accept at sign-up (C09). A new version is a new text.
    terms_version: Annotated[
        str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    ] = "1"

    # Rate limiting (ADR-0085). The secret keys the fingerprints of the addresses and emails the
    # counters are kept under; every copy of the application shares it, and it derives from no
    # password. Unset in production, the limiter is unavailable and the limited routes answer 503;
    # development and tests use a fixed value of their own (`rate_limit_secret_bytes`).
    rate_limit_secret: Annotated[SecretStr | None, Field(repr=False)] = None
    # Bounded below: a timeout under a millisecond would read as 0, which PostgreSQL takes for none.
    rate_limit_timeout_seconds: Annotated[float, Field(ge=0.05, le=30.0)] = 2.0
    # Sign-in: the pair of address and email is the strict limit, the email alone is looser, the
    # address looser still (ADR-0085, rule 10). A window is fixed and cut from the database's clock.
    rate_limit_sign_in_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 900
    rate_limit_sign_in_address_max: Annotated[int, Field(ge=1, le=10000)] = 30
    rate_limit_sign_in_email_max: Annotated[int, Field(ge=1, le=10000)] = 10
    rate_limit_sign_in_pair_max: Annotated[int, Field(ge=3, le=10000)] = 5
    # Sign-up and password reset each send an email, so each has its own quota (C02).
    rate_limit_sign_up_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 3600
    rate_limit_sign_up_address_max: Annotated[int, Field(ge=1, le=10000)] = 10
    rate_limit_sign_up_email_max: Annotated[int, Field(ge=1, le=10000)] = 3
    rate_limit_reset_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 3600
    rate_limit_reset_address_max: Annotated[int, Field(ge=1, le=10000)] = 10
    rate_limit_reset_email_max: Annotated[int, Field(ge=1, le=10000)] = 3
    # Re-authentication by an emailed code (ADR-0070): asking for one sends an email, so it is limited apart.
    rate_limit_reauthentication_code_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 3600
    rate_limit_reauthentication_code_address_max: Annotated[int, Field(ge=1, le=10000)] = 10
    rate_limit_reauthentication_code_account_max: Annotated[int, Field(ge=1, le=10000)] = 5
    # Re-authentication checks the password of the session's account, or the code emailed to it: the
    # account is the strict limit of both together, so a stolen session guesses no faster than one
    # client does at sign-in.
    rate_limit_reauthenticate_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 900
    rate_limit_reauthenticate_address_max: Annotated[int, Field(ge=1, le=10000)] = 30
    rate_limit_reauthenticate_account_max: Annotated[int, Field(ge=3, le=10000)] = 5
    # An email change request sends two emails, one to an address the account chooses: it is limited
    # per account and per new address, whichever accounts ask for it.
    rate_limit_email_change_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 3600
    rate_limit_email_change_account_max: Annotated[int, Field(ge=1, le=10000)] = 5
    rate_limit_email_change_email_max: Annotated[int, Field(ge=1, le=10000)] = 3
    # Invitations (C11): what one member may send, or send again, in one organization in a window.
    rate_limit_invitation_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 3600
    rate_limit_invitation_max: Annotated[int, Field(ge=1, le=10000)] = 30
    # The same, for one member across every organization they send from.
    rate_limit_invitation_sender_max: Annotated[int, Field(ge=1, le=10000)] = 60
    # Repeated refusals of an organization the account is not in (ADR-0054, ADR-0085): only the
    # refusals are counted, so a member's own requests are never limited.
    rate_limit_organization_refusal_window_seconds: Annotated[int, Field(ge=1, le=86400)] = 900
    rate_limit_organization_refusal_max: Annotated[int, Field(ge=1, le=10000)] = 30
    # The attempts of an operator (BKO-R8, BKO-D47): five passwords, five codes at the sign-in and
    # five fresh proofs in 15 minutes. A deployment can only make them stricter; the client address
    # is the looser limit.
    rate_limit_operator_window_seconds: Annotated[int, Field(ge=900, le=86400)] = 900
    rate_limit_operator_attempt_max: Annotated[int, Field(ge=3, le=5)] = 5
    rate_limit_operator_address_max: Annotated[int, Field(ge=5, le=10000)] = 30

    # Sign-in through an external OpenID Connect provider (ADR-0017). Off unless the three are set,
    # together; the provider then returns to `APP_PUBLIC_URL`. The secret is never logged.
    oidc_issuer: str | None = None
    oidc_client_id: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    oidc_client_secret: Annotated[SecretStr | None, Field(repr=False)] = None
    # Every call to the provider: discovery, its keys and the token endpoint (ADR-0065).
    oidc_timeout_seconds: Annotated[float, Field(gt=0, le=60.0)] = 5.0

    # The folder of the built frontend (`frontend/dist`), which the API then serves (ADR-0082).
    # Without it nothing is served: development uses Vite's server for the pages.
    frontend_directory: Path | None = None

    # File storage on local disk (ADR-0055, ADR-0057): the folder the objects live in, and the key
    # that signs the URLs of direct uploads. Unset, the file routes answer 503; the signing key is
    # derived from nothing, and development and tests use a fixed value of their own.
    storage_directory: Path | None = None
    storage_signing_secret: Annotated[SecretStr | None, Field(repr=False)] = None
    # File storage in an S3 bucket (ADR-0056, ADR-0057), chosen instead of the local disk: on when
    # the bucket is set, and then the two keys must be set too. The endpoint is left unset for
    # Amazon's own, and set for another provider or an emulator.
    storage_s3_bucket: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    storage_s3_endpoint: str | None = None
    storage_s3_region: Annotated[str, Field(min_length=1, max_length=64)] = "us-east-1"
    storage_s3_access_key_id: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    storage_s3_secret_access_key: Annotated[SecretStr | None, Field(repr=False)] = None
    # What the files of one organization may weigh together, in bytes, and how many uploads it may
    # have open at once (ADR-0055): one gibibyte by default; a project sets its own.
    storage_max_bytes_per_organization: PositiveInt = 1024 * 1024 * 1024
    storage_max_pending_uploads_per_organization: Annotated[int, Field(ge=1, le=10_000)] = 50
    # How many files one item may carry (C03): the next one is refused with `attachment_limit_reached`.
    item_attachments_max: Annotated[int, Field(ge=1, le=DEFAULT_PAGE_SIZE)] = 20
    # The most an account's data export may weigh, in bytes (C08): an export over it fails with a
    # reason instead of running for hours. One gibibyte by default; a project sets its own.
    export_max_size_bytes: PositiveInt = 1024 * 1024 * 1024

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # OpenTelemetry (ADR-0050). The exporters read their other variables (headers, timeouts)
    # themselves; the endpoints decide whether anything is exported (with none of them, no
    # exporter exists and nothing leaves the process), the service name goes on the resource
    # and the sampler pair chooses which traces are recorded.
    otel_service_name: str = Field(default="app", validation_alias="OTEL_SERVICE_NAME")
    otel_exporter_otlp_endpoint: str | None = Field(
        default=None, validation_alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    otel_exporter_otlp_traces_endpoint: str | None = Field(
        default=None, validation_alias="OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
    )
    otel_exporter_otlp_metrics_endpoint: str | None = Field(
        default=None, validation_alias="OTEL_EXPORTER_OTLP_METRICS_ENDPOINT"
    )
    # Which traces are recorded: the standard sampler names, checked at start. The default
    # records every trace unless the caller's `traceparent` says not to; a busy production
    # sets a ratio. `traceidratio` ignores the caller's flag, `parentbased_traceidratio`
    # follows it (a caller can then force a trace). A case-insensitive name; empty is unset.
    otel_traces_sampler: Literal[
        "always_on",
        "always_off",
        "traceidratio",
        "parentbased_always_on",
        "parentbased_always_off",
        "parentbased_traceidratio",
    ] = Field(default="parentbased_always_on", validation_alias="OTEL_TRACES_SAMPLER")
    otel_traces_sampler_arg: Annotated[float, Field(ge=0.0, le=1.0)] = Field(
        default=1.0, validation_alias="OTEL_TRACES_SAMPLER_ARG"
    )

    @field_validator("otel_traces_sampler", "otel_traces_sampler_arg", mode="before")
    @classmethod
    def _sampler_setting_as_the_specification_reads_it(
        cls, value: object, info: ValidationInfo
    ) -> object:
        # As the OpenTelemetry specification: an empty value is unset, a name ignores case.
        if not isinstance(value, str):
            return value
        if info.field_name is None:
            return value
        default: object = cls.model_fields[info.field_name].default
        return value.strip().lower() or default

    @field_validator("enabled_locales", mode="before")
    @classmethod
    def _split_locales(cls, value: object) -> object:
        return parse_locales(value) if isinstance(value, str) else value

    @field_validator("enabled_locales", mode="after")
    @classmethod
    def _locales_are_codes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            message = "ENABLED_LOCALES must name at least one language"
            raise ValueError(message)
        if len(set(value)) != len(value) or not all(LOCALE_FORMAT.fullmatch(c) for c in value):
            message = "ENABLED_LOCALES must be distinct language codes such as en or fr-CA"
            raise ValueError(message)
        return value

    @model_validator(mode="after")
    def _argon2_parameters_are_valid(self) -> Self:
        # Argon2 needs at least 8 KiB of memory per lane: refuse at start, naming the settings.
        try:
            self.argon2_parameters()
        except ValueError:
            message = "APP_ARGON2_MEMORY_KIB must be at least 8 times APP_ARGON2_PARALLELISM"
            raise ValueError(message) from None
        return self

    def argon2_parameters(self) -> PasswordHashParameters:
        """The cost of one password hash, as the settings give it."""
        return PasswordHashParameters(
            memory_kib=self.argon2_memory_kib,
            time_cost=self.argon2_time_cost,
            parallelism=self.argon2_parallelism,
        )

    @model_validator(mode="after")
    def _session_cookie_is_valid(self) -> Self:
        try:
            cookie = self.session_cookie()
        except ValueError:
            message = (
                "APP_SESSION_COOKIE_NAME must be letters, digits, - and _, and a name with the "
                "__Host- prefix needs APP_SESSION_COOKIE_SECURE"
            )
            raise ValueError(message) from None
        if self.environment is Environment.PRODUCTION and not is_production_cookie(cookie):
            message = (
                "in production the session cookie must be __Host-session with Secure: "
                "APP_SESSION_COOKIE_NAME and APP_SESSION_COOKIE_SECURE take another value only "
                "in development and tests"
            )
            raise ValueError(message)
        return self

    def session_cookie(self) -> SessionCookieSettings:
        """The cookie that carries the session, as the settings give it."""
        return SessionCookieSettings(
            name=self.session_cookie_name, secure=self.session_cookie_secure
        )

    def session_lifetimes(self, transport: Transport) -> SessionLifetimes:
        """How long a session of this transport lives; the caller always says which (ADR-0107)."""
        match transport:
            case "cookie":
                absolute = self.session_absolute_lifetime_seconds
                idle = self.session_idle_lifetime_seconds
            case "bearer":
                absolute = self.bearer_session_absolute_lifetime_seconds
                idle = self.bearer_session_idle_lifetime_seconds
            case _ as unreachable:
                assert_never(unreachable)
        return SessionLifetimes(absolute=timedelta(seconds=absolute), idle=timedelta(seconds=idle))

    @model_validator(mode="after")
    def _idle_lifetimes_fit_the_absolute_ones(self) -> Self:
        # An idle lifetime above the absolute one never applies: a mistake, refused at start.
        prefixes: tuple[tuple[Transport, str], ...] = (
            (COOKIE_TRANSPORT, "APP_SESSION"),
            (BEARER_TRANSPORT, "APP_BEARER_SESSION"),
        )
        for transport, prefix in prefixes:
            lifetimes = self.session_lifetimes(transport)
            if lifetimes.idle > lifetimes.absolute:
                message = (
                    f"{prefix}_IDLE_LIFETIME_SECONDS must not exceed "
                    f"{prefix}_ABSOLUTE_LIFETIME_SECONDS"
                )
                raise ValueError(message)
        return self

    def operator_session_lifetimes(self) -> SessionLifetimes:
        return SessionLifetimes(
            absolute=timedelta(seconds=self.operator_session_absolute_lifetime_seconds),
            idle=timedelta(seconds=self.operator_session_idle_lifetime_seconds),
        )

    @field_validator("rate_limit_secret", mode="after")
    @classmethod
    def _rate_limit_secret_is_long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        # An empty or short key would make the fingerprints a hash anyone can try candidates on.
        if value is not None and len(value.get_secret_value()) < MIN_RATE_LIMIT_SECRET_LENGTH:
            message = f"APP_RATE_LIMIT_SECRET must have at least {MIN_RATE_LIMIT_SECRET_LENGTH} characters"
            raise ValueError(message)
        return value

    @field_validator("storage_signing_secret", mode="after")
    @classmethod
    def _storage_signing_secret_is_long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_RATE_LIMIT_SECRET_LENGTH:
            message = (
                f"APP_STORAGE_SIGNING_SECRET must have at least {MIN_RATE_LIMIT_SECRET_LENGTH} "
                "characters"
            )
            raise ValueError(message)
        return value

    @field_validator("storage_s3_secret_access_key", mode="after")
    @classmethod
    def _storage_s3_secret_is_not_empty(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value():
            message = "APP_STORAGE_S3_SECRET_ACCESS_KEY must not be empty"
            raise ValueError(message)
        return value

    @field_validator("storage_s3_endpoint", mode="after")
    @classmethod
    def _storage_s3_endpoint_is_an_origin(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        is_origin = (
            parts.scheme in {"http", "https"}
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
            and parts.path in {"", "/"}
            and not parts.query
            and not parts.fragment
        )
        if not is_origin:
            message = (
                "APP_STORAGE_S3_ENDPOINT must be an http or https origin, such as "
                "https://store.example.org, with no credentials, path, query or fragment"
            )
            raise ValueError(message)
        return value.rstrip("/")

    def storage_is_s3(self) -> bool:
        """Whether the settings choose the S3 implementation (the bucket is set)."""
        return self.storage_s3_bucket is not None

    @model_validator(mode="after")
    def _storage_choice_is_complete_and_single(self) -> Self:
        # One implementation at a time, and no half-set bucket: refused at start, naming the settings.
        s3_values = (
            self.storage_s3_endpoint,
            self.storage_s3_access_key_id,
            self.storage_s3_secret_access_key,
        )
        if not self.storage_is_s3():
            if "storage_s3_region" in self.model_fields_set or any(
                value is not None for value in s3_values
            ):
                message = (
                    "APP_STORAGE_S3_BUCKET is required when another APP_STORAGE_S3_* setting is set"
                )
                raise ValueError(message)
            return self
        if self.storage_directory is not None:
            message = (
                "APP_STORAGE_DIRECTORY and APP_STORAGE_S3_BUCKET are two choices: set only one"
            )
            raise ValueError(message)
        if self.storage_s3_access_key_id is None or self.storage_s3_secret_access_key is None:
            message = (
                "APP_STORAGE_S3_ACCESS_KEY_ID and APP_STORAGE_S3_SECRET_ACCESS_KEY are required "
                "with APP_STORAGE_S3_BUCKET"
            )
            raise ValueError(message)
        if self.environment is Environment.PRODUCTION and (
            self.storage_s3_endpoint or ""
        ).startswith("http://"):
            message = "in production APP_STORAGE_S3_ENDPOINT must be https: files and signed addresses would travel in clear"
            raise ValueError(message)
        return self

    def storage_signing_secret_bytes(self) -> bytes | None:
        """The key that signs direct upload URLs, or `None` when production has none set."""
        if self.storage_signing_secret is not None:
            return self.storage_signing_secret.get_secret_value().encode()
        if self.environment is Environment.PRODUCTION:
            return None
        return b"development-storage-signing-secret"

    @model_validator(mode="after")
    def _rate_limits_are_consistent(self) -> Self:
        # Both directions are checked (ADR-0085, rule 10): a floor on each value in its field, and
        # here the order that keeps the pair the strict limit and the address the loosest.
        ordered = (
            self.rate_limit_sign_in_pair_max
            <= self.rate_limit_sign_in_email_max
            <= self.rate_limit_sign_in_address_max
        )
        if not ordered:
            message = (
                "APP_RATE_LIMIT_SIGN_IN_PAIR_MAX must not exceed APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX, "
                "which must not exceed APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX"
            )
            raise ValueError(message)
        for operation, identifier in (
            ("sign_up", "email"),
            ("reset", "email"),
            ("reauthentication_code", "account"),
            ("reauthenticate", "account"),
        ):
            identifier_max = getattr(self, f"rate_limit_{operation}_{identifier}_max")
            address_max = getattr(self, f"rate_limit_{operation}_address_max")
            if identifier_max > address_max:
                name = f"APP_RATE_LIMIT_{operation.upper()}"
                message = f"{name}_{identifier.upper()}_MAX must not exceed {name}_ADDRESS_MAX"
                raise ValueError(message)
        if self.rate_limit_reauthenticate_account_max > self.rate_limit_reauthenticate_address_max:
            message = (
                "APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX must not exceed "
                "APP_RATE_LIMIT_REAUTHENTICATE_ADDRESS_MAX"
            )
            raise ValueError(message)
        # The new address is the strict limit: above the account's, one account could never reach it.
        if self.rate_limit_email_change_email_max > self.rate_limit_email_change_account_max:
            message = (
                "APP_RATE_LIMIT_EMAIL_CHANGE_EMAIL_MAX must not exceed "
                "APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX"
            )
            raise ValueError(message)
        return self

    def rate_limit_secret_bytes(self) -> bytes | None:
        """The key of the counters' fingerprints, or `None` when production has none set."""
        if self.rate_limit_secret is not None:
            return self.rate_limit_secret.get_secret_value().encode()
        if self.environment is Environment.PRODUCTION:
            return None
        # Not secret: a development or test process has no attacker to keep out, and every copy
        # must still agree on the keys.
        return b"development-rate-limit-secret"

    def email_change_rate_limit_policy(self) -> EmailChangePolicy:
        """The limits of the email change requests, as the settings give them."""
        return EmailChangePolicy(
            window_seconds=self.rate_limit_email_change_window_seconds,
            account_max=self.rate_limit_email_change_account_max,
            email_max=self.rate_limit_email_change_email_max,
        )

    def rate_limit_policy(self, operation: ClientOperation) -> Policy:
        """The limits of one operation counted per client address, as the settings give them."""
        match operation:
            case Operation.SIGN_IN:
                return Policy(
                    window_seconds=self.rate_limit_sign_in_window_seconds,
                    address_max=self.rate_limit_sign_in_address_max,
                    identifier_max=self.rate_limit_sign_in_email_max,
                    pair_max=self.rate_limit_sign_in_pair_max,
                )
            case Operation.SIGN_UP:
                return Policy(
                    window_seconds=self.rate_limit_sign_up_window_seconds,
                    address_max=self.rate_limit_sign_up_address_max,
                    identifier_max=self.rate_limit_sign_up_email_max,
                )
            case Operation.PASSWORD_RESET:
                return Policy(
                    window_seconds=self.rate_limit_reset_window_seconds,
                    address_max=self.rate_limit_reset_address_max,
                    identifier_max=self.rate_limit_reset_email_max,
                )
            case Operation.REAUTHENTICATION_CODE:
                return Policy(
                    window_seconds=self.rate_limit_reauthentication_code_window_seconds,
                    address_max=self.rate_limit_reauthentication_code_address_max,
                    identifier_max=self.rate_limit_reauthentication_code_account_max,
                )
            case Operation.REAUTHENTICATE:
                return Policy(
                    window_seconds=self.rate_limit_reauthenticate_window_seconds,
                    address_max=self.rate_limit_reauthenticate_address_max,
                    identifier_max=self.rate_limit_reauthenticate_account_max,
                )
            case unreachable:
                assert_never(unreachable)

    @field_validator("public_url", "backoffice_url", mode="after")
    @classmethod
    def _address_is_an_origin(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        is_origin = (
            parts.scheme in {"http", "https"}
            and parts.hostname
            and _has_a_valid_port(parts)
            and not parts.path.strip("/")
            and not (parts.query or parts.fragment or parts.username or parts.password)
        )
        if not is_origin:
            name = f"APP_{str(info.field_name).upper()}"
            message = f"{name} must be an http or https address with no path"
            raise ValueError(message)
        return f"{parts.scheme}://{parts.netloc}"

    @field_validator("operator_fixed_totp_secret", mode="after")
    @classmethod
    def _fixed_totp_secret_is_never_in_production(
        cls, value: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        if value is None:
            return None
        # An environment that was refused is not in `info.data`: it counts as production.
        if info.data.get("environment", Environment.PRODUCTION) is Environment.PRODUCTION:
            message = (
                "APP_OPERATOR_FIXED_TOTP_SECRET is for development and tests: production refuses "
                "to start with a second factor everyone knows"
            )
            raise ValueError(message)
        if read_totp_secret(value.get_secret_value()) is None:
            message = "APP_OPERATOR_FIXED_TOTP_SECRET must be 20 bytes in base32, 32 characters"
            raise ValueError(message)
        return value

    def operator_fixed_totp_secret_bytes(self) -> bytes | None:
        """The fixed authenticator secret of development and tests, or `None` when it is not set."""
        if self.operator_fixed_totp_secret is None:
            return None
        return read_totp_secret(self.operator_fixed_totp_secret.get_secret_value())

    @field_validator("operator_totp_key", mode="after")
    @classmethod
    def _totp_key_is_32_bytes(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and _read_totp_key(value) is None:
            message = "APP_OPERATOR_TOTP_KEY must be 32 bytes in base64 (`openssl rand -base64 32`)"
            raise ValueError(message)
        return value

    def operator_totp_key_bytes(self) -> bytes | None:
        """The key of the authenticator secrets, or `None` when production has none set."""
        if self.operator_totp_key is not None:
            return _read_totp_key(self.operator_totp_key)
        if self.environment is Environment.PRODUCTION:
            return None
        # Not secret, like the rate limits' value: it protects no real operator.
        return b"development-operator-totp-key-32"

    @field_validator("oidc_issuer", mode="after")
    @classmethod
    def _oidc_issuer_is_an_address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.netloc
            or parts.query
            or parts.fragment
        ):
            message = "APP_OIDC_ISSUER must be an http or https address with no query"
            raise ValueError(message)
        return value

    def oidc_is_configured(self) -> bool:
        """Whether sign-in through an external provider is on: the issuer, client and secret are set."""
        return (
            self.oidc_issuer is not None
            and self.oidc_client_id is not None
            and self.oidc_client_secret is not None
        )

    @model_validator(mode="after")
    def _oidc_is_complete_and_safe(self) -> Self:
        # Activated by configuration (ADR-0017): all of it, or none of it. A half-set provider is
        # a typo, and a process that ignored it would show no provider with no word of why.
        names = (self.oidc_issuer, self.oidc_client_id, self.oidc_client_secret)
        if any(value is not None for value in names) and not self.oidc_is_configured():
            message = (
                "APP_OIDC_ISSUER, APP_OIDC_CLIENT_ID and APP_OIDC_CLIENT_SECRET are set together "
                "or not at all"
            )
            raise ValueError(message)
        if not self.oidc_is_configured():
            return self
        if self.public_url is None:
            message = "APP_OIDC_ISSUER needs APP_PUBLIC_URL: the provider returns to that address"
            raise ValueError(message)
        # The code and the client's secret travel to the provider: never in clear in production.
        if self.environment is Environment.PRODUCTION and not (self.oidc_issuer or "").startswith(
            "https://"
        ):
            message = "in production APP_OIDC_ISSUER must be an https address"
            raise ValueError(message)
        return self

    @model_validator(mode="after")
    def _resend_has_its_key_and_a_safe_address(self) -> Self:
        # Chosen by configuration: a process that would start without the key of the provider it
        # was told to use would only fail at the first email, in the worker, minutes later.
        if self.email_provider != "resend":
            return self
        if self.email_resend_api_key is None or not self.email_resend_api_key.get_secret_value():
            message = "APP_EMAIL_PROVIDER=resend needs APP_EMAIL_RESEND_API_KEY"
            raise ValueError(message)
        try:
            parts = urlsplit(self.email_resend_base_url)
        except ValueError:
            parts = urlsplit("")
        scheme = parts.scheme
        if scheme not in {"http", "https"} or not parts.netloc:
            message = "APP_EMAIL_RESEND_BASE_URL must be an http or https address"
            raise ValueError(message)
        # The key travels in every call: never in clear in production.
        if self.environment is Environment.PRODUCTION and scheme != "https":
            message = "in production APP_EMAIL_RESEND_BASE_URL must be an https address"
            raise ValueError(message)
        return self

    @model_validator(mode="after")
    def _webhook_secrets_are_in_the_providers_format(self) -> Self:
        # A secret that cannot sign anything would make every event a `401` with no hint why.
        try:
            self.email_resend_webhook_secret_keys()
        except ValueError:
            message = (
                "APP_EMAIL_RESEND_WEBHOOK_SECRETS must be one or more secrets of the form "
                "whsec_<base64>, separated by commas"
            )
            raise ValueError(message) from None
        return self

    def email_resend_webhook_secret_keys(self) -> tuple[bytes, ...]:
        """The keys of the signing secrets, decoded; empty when none is set.

        Raises `ValueError` for a value that is not `whsec_` followed by base64, or holds none.
        """
        if self.email_resend_webhook_secrets is None:
            return ()
        values = [
            part.strip()
            for part in self.email_resend_webhook_secrets.get_secret_value().split(",")
            if part.strip()
        ]
        if not values:
            raise ValueError("no secret between the commas")
        return tuple(decode_webhook_secret(value) for value in values)

    @model_validator(mode="after")
    def _shutdown_fits_the_grace_period(self) -> Self:
        if self.shutdown_drain_seconds + self.shutdown_timeout_seconds >= (
            self.platform_grace_period_seconds
        ):
            message = (
                "APP_SHUTDOWN_DRAIN_SECONDS plus APP_SHUTDOWN_TIMEOUT_SECONDS must stay below "
                "APP_PLATFORM_GRACE_PERIOD_SECONDS, or the platform kills the process mid-shutdown"
            )
            raise ValueError(message)
        return self


def _read_totp_key(value: SecretStr) -> bytes | None:
    try:
        key = base64.b64decode(value.get_secret_value(), validate=True)
    except ValueError:
        return None
    return key if len(key) == TOTP_ENCRYPTION_KEY_BYTES else None


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read the settings and the release flags, once.

    In the test environment every flag not set by its own variable is on, so the suites run the
    path being built; production and development take each flag's default (ADR-0089).
    """
    # The one read of the process environment for flags; a test passes its own mapping.
    variables = os.environ if environ is None else environ  # noqa: TID251
    settings = Settings()
    flags = resolve_enabled_flags(FLAGS, variables, all_on=settings.environment is Environment.TEST)
    return settings.model_copy(update={"enabled_flags": flags})


def invalid_setting_names(error: ValidationError) -> list[str]:
    """The names of the settings that were refused, never their values or the error's text.

    Settings that contradict each other are refused together, so the error is on none of them: the
    names are the settings its message holds.
    """
    known = {
        str(field.validation_alias or f"APP_{name.upper()}")
        for name, field in Settings.model_fields.items()
    }
    names: set[str] = set()
    for problem in error.errors():
        if problem["loc"]:
            names.add(str(problem["loc"][0]))
        else:
            names |= known.intersection(SETTING_NAME.findall(problem["msg"]))
    return sorted(names)
