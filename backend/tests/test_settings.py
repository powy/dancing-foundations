"""The settings are typed, read from `APP_*` variables and immutable (ADR-0047)."""

import json

import pytest
from pydantic import ValidationError

from app import check_configuration
from app.core.config import Environment, Settings, load_settings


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
