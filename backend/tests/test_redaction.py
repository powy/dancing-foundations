"""Redaction removes the values of sensitive keys and secrets inside text (ADR-0050)."""

import pytest

from app.core.redaction import REDACTED, is_sensitive_key, redact, redact_text


@pytest.mark.parametrize(
    "key",
    [
        "password",
        "new_password",
        "Authorization",
        "Set-Cookie",
        "api-key",
        "access_token",
        "x_csrf",
    ],
)
def test_a_key_that_names_a_secret_is_sensitive(key: str) -> None:
    assert is_sensitive_key(key)


@pytest.mark.parametrize("key", ["email_count", "method", "route", "status"])
def test_an_ordinary_key_is_kept(key: str) -> None:
    assert not is_sensitive_key(key)


def test_the_value_of_a_sensitive_key_is_replaced_at_every_depth() -> None:
    value = {"user": "a", "password": "p1", "nested": {"api_key": "k", "items": [{"token": "t"}]}}

    assert redact(value) == {
        "user": "a",
        "password": REDACTED,
        "nested": {"api_key": REDACTED, "items": [{"token": REDACTED}]},
    }


def test_redaction_returns_a_copy_and_leaves_its_input_alone() -> None:
    value = {"password": "p1", "nested": {"token": "t"}}

    redact(value)

    assert value == {"password": "p1", "nested": {"token": "t"}}


def test_a_value_nested_too_deep_is_replaced() -> None:
    value: dict[str, object] = {"end": "x"}
    for _ in range(12):
        value = {"level": value}

    assert "x" not in str(redact(value))


def test_the_password_of_a_url_is_removed() -> None:
    text = "connecting to postgresql://app_user:hunter2@db:5432/app failed"

    assert redact_text(text) == f"connecting to postgresql://app_user:{REDACTED}@db:5432/app failed"


@pytest.mark.parametrize(
    "text",
    [
        "password=hunter2 done",
        "token: hunter2",
        "api_key=hunter2&x=1",
        "Authorization: Bearer hunter2",
    ],
)
def test_the_value_of_a_secret_pair_in_a_message_is_removed(text: str) -> None:
    assert "hunter2" not in redact_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Basic hunter2",
        '{"password": "hunter2"}',
        "GET /f?X-Amz-Signature=hunter2&x=1",
        "cookie=hunter2",
    ],
)
def test_more_shapes_of_a_secret_pair_are_removed(text: str) -> None:
    assert "hunter2" not in redact_text(text)


def test_an_object_that_is_not_a_plain_value_is_redacted_through_its_text() -> None:
    class Holder:
        def __str__(self) -> str:
            return "holder password=hunter2"

    assert "hunter2" not in str(redact(Holder()))


def test_a_long_run_of_name_characters_is_redacted_in_linear_time() -> None:
    redact_text("a-" * 50_000)
