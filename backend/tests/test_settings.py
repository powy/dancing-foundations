"""The settings are typed, read from `APP_*` variables and immutable (ADR-0047)."""

import base64
import json
from datetime import timedelta

import pytest
from foundation_auth.sessions import SessionLifetimes
from pydantic import SecretStr, ValidationError

from app import check_configuration
from app.core.config import Environment, Settings, invalid_setting_names, load_settings

# The published secret of RFC 6238's test vectors.
PUBLISHED_KEY = base64.b32encode(b"12345678901234567890").decode("ascii")


def test_a_process_with_no_configuration_is_a_production_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)

    assert load_settings().environment is Environment.PRODUCTION


def test_the_environment_is_read_from_its_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "development")

    assert load_settings().environment is Environment.DEVELOPMENT


def test_an_unknown_environment_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "staging")

    with pytest.raises(ValidationError):
        load_settings()


def test_the_settings_cannot_be_changed() -> None:
    settings = Settings(environment=Environment.TEST)

    with pytest.raises(ValidationError):
        settings.environment = Environment.PRODUCTION  # type: ignore[misc]


def test_argon2_memory_below_eight_kib_per_lane_stops_the_start_naming_the_setting() -> None:
    with pytest.raises(ValueError, match="APP_ARGON2_MEMORY_KIB"):
        Settings(argon2_memory_kib=8, argon2_parallelism=2)


@pytest.mark.parametrize(
    "address",
    [
        "admin.example.org",
        "ftp://admin.example.org",
        "https://admin.example.org/path",
        "https://admin.example.org:abc",
    ],
)
def test_a_backoffice_address_that_is_no_origin_stops_the_start_naming_the_setting(
    address: str,
) -> None:
    with pytest.raises(ValueError, match="APP_BACKOFFICE_URL"):
        Settings(environment=Environment.TEST, backoffice_url=address)


@pytest.mark.req("CASE-OPS-006")
@pytest.mark.parametrize("environment", [None, "production"], ids=["no environment", "production"])
def test_production_refuses_the_fixed_authenticator_secret_and_names_it_without_its_value(
    monkeypatch: pytest.MonkeyPatch, environment: str | None
) -> None:
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    if environment is not None:
        monkeypatch.setenv("APP_ENVIRONMENT", environment)
    monkeypatch.setenv("APP_OPERATOR_FIXED_TOTP_SECRET", PUBLISHED_KEY)

    with pytest.raises(ValidationError, match="APP_OPERATOR_FIXED_TOTP_SECRET") as refused:
        load_settings()

    assert invalid_setting_names(refused.value) == ["operator_fixed_totp_secret"]
    assert PUBLISHED_KEY not in str(refused.value)


@pytest.mark.req("CASE-OPS-006")
def test_an_unknown_environment_does_not_let_the_fixed_authenticator_secret_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "staging")
    monkeypatch.setenv("APP_OPERATOR_FIXED_TOTP_SECRET", PUBLISHED_KEY)

    with pytest.raises(ValidationError) as refused:
        load_settings()

    assert invalid_setting_names(refused.value) == ["environment", "operator_fixed_totp_secret"]


@pytest.mark.req("CASE-OPS-006")
@pytest.mark.parametrize("environment", [Environment.DEVELOPMENT, Environment.TEST])
def test_development_and_tests_accept_the_fixed_authenticator_secret_and_never_show_it(
    environment: Environment,
) -> None:
    settings = Settings(
        environment=environment, operator_fixed_totp_secret=SecretStr(PUBLISHED_KEY)
    )

    assert settings.operator_fixed_totp_secret_bytes() == b"12345678901234567890"
    assert PUBLISHED_KEY not in repr(settings)
    assert Settings(environment=environment).operator_fixed_totp_secret_bytes() is None


@pytest.mark.parametrize(
    "value",
    ["", PUBLISHED_KEY[:-1], PUBLISHED_KEY + "GEZDGNBV", PUBLISHED_KEY.lower(), "1" * 32],
    ids=["empty", "short", "long", "lowercase", "not base32"],
)
def test_a_fixed_authenticator_secret_that_is_not_20_bytes_in_base32_stops_the_start(
    value: str,
) -> None:
    with pytest.raises(ValidationError, match="APP_OPERATOR_FIXED_TOTP_SECRET"):
        Settings(environment=Environment.TEST, operator_fixed_totp_secret=SecretStr(value))


@pytest.mark.parametrize("environment", [Environment.DEVELOPMENT, Environment.TEST])
def test_only_production_has_no_default_key_of_the_authenticator_secrets(
    environment: Environment,
) -> None:
    assert len(Settings(environment=environment).operator_totp_key_bytes() or b"") == 32
    assert Settings(environment=Environment.PRODUCTION).operator_totp_key_bytes() is None


def test_the_key_of_the_authenticator_secrets_is_read_and_never_shown() -> None:
    written = base64.b64encode(bytes(range(32))).decode()

    settings = Settings(environment=Environment.PRODUCTION, operator_totp_key=SecretStr(written))

    assert settings.operator_totp_key_bytes() == bytes(range(32))
    assert written not in repr(settings)


@pytest.mark.parametrize(
    "value",
    ["", "A" * 42, base64.b64encode(bytes(31)).decode(), base64.b64encode(bytes(33)).decode()]
    + [base64.b64encode(bytes(32)).decode() + "\n!"],
    ids=["empty", "not base64", "31 bytes", "33 bytes", "a stray character"],
)
def test_a_key_that_is_not_32_bytes_in_base64_stops_the_start(value: str) -> None:
    with pytest.raises(ValidationError, match="APP_OPERATOR_TOTP_KEY"):
        Settings(environment=Environment.TEST, operator_totp_key=SecretStr(value))


@pytest.mark.req("BKO-R6")
def test_the_lifetimes_of_an_operators_session_can_only_be_shortened() -> None:
    names = ("operator_session_idle_lifetime_seconds", "operator_session_absolute_lifetime_seconds")

    assert Settings().operator_session_lifetimes() == SessionLifetimes(
        absolute=timedelta(hours=12), idle=timedelta(minutes=30)
    )
    shortest = Settings.model_validate(dict.fromkeys(names, 300))
    assert shortest.operator_session_lifetimes() == SessionLifetimes(
        absolute=timedelta(minutes=5), idle=timedelta(minutes=5)
    )
    for name, refused in zip(names, (1801, 43201), strict=True):
        for seconds in (refused, 299):
            with pytest.raises(ValidationError) as error:
                Settings.model_validate({name: seconds})
            assert invalid_setting_names(error.value) == [name]


@pytest.mark.req("BKO-R8")
def test_the_limits_of_an_operators_attempts_can_only_be_made_stricter() -> None:
    settings = Settings()
    assert settings.rate_limit_operator_window_seconds == 900
    assert settings.rate_limit_operator_attempt_max == 5
    for name, refused in (
        ("rate_limit_operator_window_seconds", 899),
        ("rate_limit_operator_attempt_max", 6),
        # A lower one would refuse an operator who mistypes twice.
        ("rate_limit_operator_attempt_max", 2),
        # The client address stays the looser limit.
        ("rate_limit_operator_address_max", 4),
    ):
        with pytest.raises(ValidationError) as error:
            Settings.model_validate({name: refused})
        assert invalid_setting_names(error.value) == [name]


@pytest.mark.req("CASE-SESSION-003")
def test_production_starts_only_with_the_host_prefixed_secure_cookie() -> None:
    assert Settings(environment=Environment.PRODUCTION).session_cookie().name == "__Host-session"
    for name, secure in (("session", False), ("session", True), ("__Host-session", False)):
        with pytest.raises(ValueError, match="SESSION_COOKIE"):
            Settings(
                environment=Environment.PRODUCTION,
                session_cookie_name=name,
                session_cookie_secure=secure,
            )


@pytest.mark.req("CASE-SESSION-003")
def test_development_and_tests_may_use_a_plain_cookie() -> None:
    for environment in (Environment.DEVELOPMENT, Environment.TEST):
        settings = Settings(
            environment=environment, session_cookie_name="session", session_cookie_secure=False
        )

        assert settings.session_cookie().secure is False


@pytest.mark.req("CASE-SESSION-003")
def test_a_host_prefixed_cookie_that_is_not_secure_is_refused_outside_production_too() -> None:
    with pytest.raises(ValueError, match="__Host-"):
        Settings(environment=Environment.DEVELOPMENT, session_cookie_secure=False)


@pytest.mark.req("CASE-SESSION-002")
def test_the_session_lifetimes_default_to_90_days_and_14_days() -> None:
    lifetimes = Settings().session_lifetimes("cookie")

    assert (lifetimes.absolute.days, lifetimes.idle.days) == (90, 14)


@pytest.mark.req("MOB-R11")
@pytest.mark.req("CASE-MOBILE-004")
def test_the_bearer_lifetimes_default_to_a_year_and_90_days_and_have_their_own_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default = Settings().session_lifetimes("bearer")
    monkeypatch.setenv("APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS", "7200")
    monkeypatch.setenv("APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS", "3600")
    chosen = load_settings()

    assert (default.absolute.days, default.idle.days) == (365, 90)
    bearer = chosen.session_lifetimes("bearer")
    assert (bearer.absolute.total_seconds(), bearer.idle.total_seconds()) == (7200, 3600)
    cookie = chosen.session_lifetimes("cookie")
    assert (cookie.absolute.days, cookie.idle.days) == (90, 14)


@pytest.mark.req("MOB-R11")
@pytest.mark.req("CASE-MOBILE-004")
@pytest.mark.parametrize("prefix", ["session", "bearer_session"])
@pytest.mark.parametrize("bearer_sessions_enabled", [True, False])
def test_an_idle_lifetime_above_the_absolute_one_stops_the_start_naming_both_settings(
    prefix: str, bearer_sessions_enabled: bool
) -> None:
    absolute, idle = f"{prefix}_absolute_lifetime_seconds", f"{prefix}_idle_lifetime_seconds"
    common = {"environment": "test", "bearer_sessions_enabled": bearer_sessions_enabled}

    equal = Settings.model_validate({**common, absolute: 60, idle: 60})
    with pytest.raises(ValidationError) as refused:
        Settings.model_validate({**common, absolute: 60, idle: 61})

    assert getattr(equal, idle) == 60
    assert f"APP_{idle.upper()}" in str(refused.value)
    assert f"APP_{absolute.upper()}" in str(refused.value)


@pytest.mark.parametrize(
    ("values", "named"),
    [
        (
            {"APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS": "31536001"},
            "APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS, APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS",
        ),
        # The message of this one also holds the pattern `APP_STORAGE_S3_*`, which is no setting.
        ({"APP_STORAGE_S3_REGION": "eu-west-3"}, "APP_STORAGE_S3_BUCKET"),
    ],
)
def test_the_configuration_check_names_the_settings_that_contradict_each_other(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    values: dict[str, str],
    named: str,
) -> None:
    for name, value in values.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(SystemExit) as stopped:
        check_configuration.main(["--json"])

    assert stopped.value.code == 1
    assert json.loads(capsys.readouterr().out) == {
        "ok": False,
        "error": f"the settings are invalid: {named}",
    }


@pytest.mark.req("CASE-SESSION-003")
def test_the_secure_flag_reads_the_four_words_of_the_contract_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENVIRONMENT", "development")
    monkeypatch.setenv("APP_SESSION_COOKIE_NAME", "session")
    for word, expected in (("false", False), ("0", False), ("true", True), ("1", True)):
        monkeypatch.setenv("APP_SESSION_COOKIE_SECURE", word)
        assert load_settings().session_cookie_secure is expected
    monkeypatch.setenv("APP_SESSION_COOKIE_SECURE", "no")
    with pytest.raises(ValidationError):
        load_settings()


@pytest.fixture(autouse=True)
def no_development_storage_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """`mise` sets the folder of development for every command; these tests choose their own storage."""
    monkeypatch.delenv("APP_STORAGE_DIRECTORY", raising=False)


S3_SETTINGS: dict[str, str | None] = {
    "storage_s3_bucket": "files",
    "storage_s3_access_key_id": "key-id",
    "storage_s3_secret_access_key": "a-secret-key",
}


def test_the_s3_settings_choose_the_s3_storage() -> None:
    settings = Settings.model_validate({"environment": "test", **S3_SETTINGS})

    assert settings.storage_is_s3()
    assert settings.storage_s3_region == "us-east-1"
    assert "a-secret-key" not in repr(settings)


def test_no_s3_setting_leaves_the_storage_to_the_folder() -> None:
    assert not Settings(environment=Environment.TEST).storage_is_s3()


@pytest.mark.parametrize(
    ("values", "named"),
    [
        ({"storage_s3_bucket": "files"}, "APP_STORAGE_S3_ACCESS_KEY_ID"),
        (
            {**S3_SETTINGS, "storage_s3_secret_access_key": None},
            "APP_STORAGE_S3_SECRET_ACCESS_KEY",
        ),
        ({**S3_SETTINGS, "storage_directory": "files"}, "APP_STORAGE_DIRECTORY"),
        ({"storage_s3_access_key_id": "key-id"}, "APP_STORAGE_S3_BUCKET"),
        ({**S3_SETTINGS, "storage_s3_endpoint": "ftp://store"}, "APP_STORAGE_S3_ENDPOINT"),
        ({**S3_SETTINGS, "storage_s3_endpoint": "https://store/?a=b"}, "APP_STORAGE_S3_ENDPOINT"),
        ({**S3_SETTINGS, "storage_s3_endpoint": "https://k:s@store"}, "APP_STORAGE_S3_ENDPOINT"),
        ({**S3_SETTINGS, "storage_s3_endpoint": "https://store/bucket"}, "APP_STORAGE_S3_ENDPOINT"),
        ({**S3_SETTINGS, "storage_s3_secret_access_key": ""}, "APP_STORAGE_S3_SECRET_ACCESS_KEY"),
        ({"storage_s3_region": "eu-west-1"}, "APP_STORAGE_S3_BUCKET"),
        (
            {**S3_SETTINGS, "storage_s3_endpoint": "http://store", "environment": "production"},
            "must be https",
        ),
    ],
)
def test_a_wrong_storage_setting_stops_the_start_naming_the_setting(
    values: dict[str, str | None], named: str
) -> None:
    with pytest.raises(ValueError, match=named):
        Settings.model_validate({"environment": "test", **values})
