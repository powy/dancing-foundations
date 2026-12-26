"""The session contract of ADR-0018: cookie, lifetimes, transports."""

from datetime import UTC, datetime, timedelta

import pytest
from foundation_auth.sessions import (
    DEVELOPMENT_COOKIE_NAME,
    LAST_SEEN_INTERVAL,
    PRODUCTION_COOKIE_NAME,
    BearerAndCookie,
    BearerCredentials,
    CookieSession,
    SessionActive,
    SessionCookieSettings,
    SessionExpired,
    SessionLifetimes,
    clear_cookie_header,
    cookie_token,
    is_production_cookie,
    resolve_credentials,
    session_state,
    set_cookie_header,
)

PRODUCTION = SessionCookieSettings(PRODUCTION_COOKIE_NAME, secure=True)
DEVELOPMENT = SessionCookieSettings(DEVELOPMENT_COOKIE_NAME, secure=False)
START = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
LIFETIMES = SessionLifetimes(absolute=timedelta(days=90), idle=timedelta(days=14))


@pytest.mark.req("CASE-SESSION-003")
def test_the_production_cookie_is_host_prefixed_secure_httponly_lax_with_no_domain() -> None:
    header = set_cookie_header(PRODUCTION, "token", 600)

    assert header.split("; ") == [
        "__Host-session=token",
        "Max-Age=600",
        "Path=/",
        "HttpOnly",
        "Secure",
        "SameSite=Lax",
    ]
    assert "Domain" not in header


@pytest.mark.req("CASE-SESSION-003")
def test_the_development_cookie_has_a_plain_name_and_no_secure_flag_and_the_same_other_attributes() -> (
    None
):
    header = set_cookie_header(DEVELOPMENT, "token", 600)

    assert header.split("; ") == [
        "session=token",
        "Max-Age=600",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
    ]


@pytest.mark.req("CASE-SESSION-003")
def test_clearing_the_cookie_expires_it_with_the_same_name_and_attributes() -> None:
    assert (
        clear_cookie_header(PRODUCTION)
        == "__Host-session=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Lax"
    )


def test_a_cookie_that_no_link_of_another_site_may_carry_is_strict_when_set_and_when_cleared() -> (
    None
):
    strict = SessionCookieSettings("__Host-x", secure=True, same_site="Strict")

    assert set_cookie_header(strict, "token", 600).endswith("; Secure; SameSite=Strict")
    assert clear_cookie_header(strict).endswith("; Secure; SameSite=Strict")


@pytest.mark.req("CASE-SESSION-003")
def test_only_the_host_prefixed_secure_cookie_is_the_production_one() -> None:
    assert is_production_cookie(PRODUCTION)
    assert not is_production_cookie(DEVELOPMENT)
    assert not is_production_cookie(SessionCookieSettings("session", secure=True))


@pytest.mark.req("CASE-SESSION-003")
def test_a_host_prefixed_cookie_that_is_not_secure_cannot_be_built() -> None:
    with pytest.raises(ValueError, match="Secure"):
        SessionCookieSettings("__Host-session", secure=False)


@pytest.mark.req("CASE-SESSION-003")
@pytest.mark.parametrize("name", ["", "a b", "a;b", "a=b", "é"])
def test_a_cookie_name_with_a_character_that_breaks_the_header_cannot_be_built(name: str) -> None:
    with pytest.raises(ValueError, match="name"):
        SessionCookieSettings(name, secure=True)


@pytest.mark.req("CASE-SESSION-004")
def test_the_token_is_read_from_the_cookie_among_others() -> None:
    assert cookie_token("a=1; __Host-session=abc; b=2", PRODUCTION) == "abc"


@pytest.mark.req("CASE-SESSION-004")
@pytest.mark.parametrize(
    "header", [None, "", "other=1", "x__Host-session=abc", "__Host-session=a; __Host-session=b"]
)
def test_no_token_without_exactly_one_cookie_of_the_name(header: str | None) -> None:
    assert cookie_token(header, PRODUCTION) is None


@pytest.mark.req("CASE-SESSION-002")
def test_a_session_within_both_lifetimes_is_active_and_not_touched_when_seen_recently() -> None:
    state = session_state(
        LIFETIMES,
        now=START + timedelta(minutes=1),
        expires_at=LIFETIMES.expires_at(START),
        last_seen_at=START,
    )

    assert state == SessionActive(touch=False)


@pytest.mark.req("CASE-SESSION-002")
def test_last_seen_is_due_for_an_update_after_the_interval() -> None:
    state = session_state(
        LIFETIMES,
        now=START + LAST_SEEN_INTERVAL,
        expires_at=LIFETIMES.expires_at(START),
        last_seen_at=START,
    )

    assert state == SessionActive(touch=True)


def test_an_application_may_ask_for_the_last_use_to_be_written_more_often() -> None:
    def touched_after(elapsed: timedelta) -> object:
        return session_state(
            LIFETIMES,
            now=START + elapsed,
            expires_at=LIFETIMES.expires_at(START),
            last_seen_at=START,
            last_seen_interval=timedelta(minutes=1),
        )

    assert touched_after(timedelta(seconds=59)) == SessionActive(touch=False)
    assert touched_after(timedelta(seconds=60)) == SessionActive(touch=True)


@pytest.mark.req("CASE-SESSION-002")
def test_a_session_idle_for_the_idle_lifetime_is_expired() -> None:
    expires_at = LIFETIMES.expires_at(START)

    just_before = START + LIFETIMES.idle - timedelta(seconds=1)
    at_limit = START + LIFETIMES.idle

    assert isinstance(
        session_state(LIFETIMES, now=just_before, expires_at=expires_at, last_seen_at=START),
        SessionActive,
    )
    assert session_state(LIFETIMES, now=at_limit, expires_at=expires_at, last_seen_at=START) == (
        SessionExpired()
    )


@pytest.mark.req("CASE-SESSION-002")
def test_a_session_at_its_absolute_expiry_is_expired_however_recently_it_was_seen() -> None:
    expires_at = LIFETIMES.expires_at(START)

    state = session_state(
        LIFETIMES,
        now=expires_at,
        expires_at=expires_at,
        last_seen_at=expires_at - timedelta(seconds=1),
    )

    assert state == SessionExpired()


@pytest.mark.req("CASE-SESSION-002")
def test_lifetimes_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        SessionLifetimes(absolute=timedelta(0), idle=timedelta(days=1))
    with pytest.raises(ValueError, match="positive"):
        SessionLifetimes(absolute=timedelta(days=1), idle=timedelta(seconds=-1))


@pytest.mark.req("CASE-SESSION-005")
def test_a_cookie_alone_is_the_cookie_transport() -> None:
    credentials = resolve_credentials({"cookie": "__Host-session=abc"}, PRODUCTION)

    assert credentials == CookieSession("abc")


@pytest.mark.req("CASE-SESSION-005")
def test_no_credentials_is_a_cookie_request_with_no_token() -> None:
    assert resolve_credentials({}, PRODUCTION) == CookieSession(None)


@pytest.mark.req("CASE-SESSION-005")
@pytest.mark.parametrize(
    "cookie", ["__Host-session=abc", "__Host-session=", "__Host-session=a; __Host-session=b"]
)
def test_a_cookie_with_a_bearer_header_is_refused_whatever_the_cookie_holds(cookie: str) -> None:
    headers = {"cookie": cookie, "authorization": "Bearer bogus"}

    assert resolve_credentials(headers, PRODUCTION) == BearerAndCookie()


@pytest.mark.req("CASE-SESSION-005")
@pytest.mark.parametrize("authorization", ["Bearer abc", "bearer abc", "BEARER  abc "])
def test_a_bearer_header_without_the_session_cookie_is_the_bearer_transport(
    authorization: str,
) -> None:
    headers = {"cookie": "theme=dark", "authorization": authorization}

    assert resolve_credentials(headers, PRODUCTION) == BearerCredentials("abc")


@pytest.mark.req("CASE-SESSION-005")
@pytest.mark.parametrize(
    "authorization", ["", "Bearer", "Bearer ", "Basic abc", "abc", "Bearerabc"]
)
def test_an_authorization_header_with_no_bearer_token_holds_none(authorization: str) -> None:
    credentials = resolve_credentials({"authorization": authorization}, PRODUCTION)

    assert credentials == BearerCredentials(None)


@pytest.mark.req("CASE-SESSION-005")
def test_the_token_of_a_request_is_not_in_the_text_of_its_credentials() -> None:
    by_cookie = resolve_credentials({"cookie": "__Host-session=secret-value"}, PRODUCTION)
    by_header = resolve_credentials({"authorization": "Bearer secret-value"}, PRODUCTION)

    assert "secret-value" not in repr(by_cookie) + repr(by_header)
