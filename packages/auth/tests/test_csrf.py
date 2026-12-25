"""The CSRF contract of ADR-0018: the custom header on every unsafe request, and the Origin check.

A request with neither an `Origin` nor a cookie needs the header alone (ADR-0107).
"""

import pytest
from foundation_auth.csrf import (
    CSRF_HEADER,
    CsrfAccepted,
    CsrfRefused,
    check_csrf,
    request_origin,
)

OWN = "https://localhost"
PROOF = {"origin": OWN, CSRF_HEADER: "1"}


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "post", "PROPFIND"])
def test_an_unsafe_request_with_its_origin_and_header_is_accepted(method: str) -> None:
    assert check_csrf(method, PROOF, OWN) == CsrfAccepted()


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "get"])
def test_a_safe_request_needs_no_proof(method: str) -> None:
    assert check_csrf(method, {}, OWN) == CsrfAccepted()


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {CSRF_HEADER: "1"},
        {"origin": OWN},
        {"origin": "null", CSRF_HEADER: "1"},
        {"origin": "https://evil.example", CSRF_HEADER: "1"},
        {"origin": "http://localhost", CSRF_HEADER: "1"},
        {"origin": "https://localhost:8443", CSRF_HEADER: "1"},
        {"origin": "https://localhost.evil.example", CSRF_HEADER: "1"},
        {"origin": OWN, CSRF_HEADER: ""},
        {"origin": OWN, CSRF_HEADER: "0"},
    ],
)
def test_an_unsafe_request_missing_a_proof_or_from_another_origin_is_refused(
    headers: dict[str, str],
) -> None:
    assert isinstance(check_csrf("POST", headers, OWN), CsrfRefused)


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize("own_origin", [OWN, None])
def test_an_unsafe_request_with_neither_origin_nor_cookie_needs_the_header_alone(
    own_origin: str | None,
) -> None:
    header = {CSRF_HEADER: "1"}

    assert check_csrf("POST", header, own_origin, carries_cookie=False) == CsrfAccepted()
    assert isinstance(check_csrf("POST", header, own_origin, carries_cookie=True), CsrfRefused)


@pytest.mark.req("CASE-SESSION-006")
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {CSRF_HEADER: ""},
        {CSRF_HEADER: "0"},
        {"origin": OWN},
        {"origin": "", CSRF_HEADER: "1"},
        {"origin": "null", CSRF_HEADER: "1"},
        {"origin": "https://evil.example", CSRF_HEADER: "1"},
    ],
)
def test_a_request_with_no_cookie_is_refused_for_its_origin_or_its_missing_header(
    headers: dict[str, str],
) -> None:
    assert isinstance(check_csrf("POST", headers, OWN, carries_cookie=False), CsrfRefused)


@pytest.mark.req("CASE-SESSION-006")
def test_an_unsafe_request_to_an_unknown_origin_is_refused() -> None:
    assert isinstance(check_csrf("POST", PROOF, None), CsrfRefused)


@pytest.mark.req("CASE-SESSION-006")
def test_the_origin_of_a_request_is_its_scheme_and_host() -> None:
    assert request_origin("https", "localhost") == "https://localhost"
    assert request_origin("http", "localhost:5173") == "http://localhost:5173"
    assert request_origin("https", "Example.COM:443") == "https://example.com"
    assert request_origin("http", "localhost:80") == "http://localhost"
    assert request_origin("https", "localhost:8443") == "https://localhost:8443"
    assert request_origin("https", None) is None
    assert request_origin("https", "") is None
