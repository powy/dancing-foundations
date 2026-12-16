"""The OIDC adapter's configuration and its calls, without a database or a real provider.

The calls are answered by an httpx mock transport (ADR-0065): a slow or failing provider, a
discovery document of another issuer, a token endpoint that refuses. The real provider is the
subject of `tests/database/test_oidc.py`.
"""

import asyncio
import base64
import time
from collections.abc import AsyncIterator, Callable, Iterator

import httpx
import pytest
import stamina
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Environment, Settings
from app.main import create_app
from app.platform.accounts.oidc.adapter import ATTEMPTS, OidcAdapter, ProviderError

ISSUER = "https://provider.example.org"
CLIENT = "the client"
SECRET = "the secret/with+odd chars"  # noqa: S105 - a made-up test value
CALLBACK = "https://app.example.org/api/auth/oidc/callback"
DISCOVERY: dict[str, object] = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/authorize",
    "token_endpoint": f"{ISSUER}/token",
    "jwks_uri": f"{ISSUER}/jwks",
}
KEYS: dict[str, object] = {"keys": []}


@pytest.fixture(autouse=True)
def no_waiting_between_retries() -> Iterator[None]:
    # The retries happen, immediately: stamina's test mode keeps them and drops the backoff.
    stamina.set_testing(True, attempts=ATTEMPTS)
    yield
    stamina.set_testing(False)


def adapter_for(handler: Callable[[httpx.Request], httpx.Response]) -> OidcAdapter:
    return OidcAdapter(
        issuer=ISSUER,
        client_id=CLIENT,
        client_secret=SECRET,
        redirect_uri=CALLBACK,
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def provider_answering(
    discovery: dict[str, object] | None = None,
    token: httpx.Response | None = None,
    log: list[httpx.Request] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    def handle(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(request)
        match request.url.path:
            case "/.well-known/openid-configuration":
                return httpx.Response(200, json=DISCOVERY if discovery is None else discovery)
            case "/jwks":
                return httpx.Response(200, json=KEYS)
            case "/token":
                return token or httpx.Response(200, json={"id_token": "the.id.token"})
        return httpx.Response(404)

    return handle


@pytest.mark.req("CASE-AUTH-019")
def test_the_authorization_endpoint_comes_from_the_discovery_document() -> None:
    provider = asyncio.run(adapter_for(provider_answering()).provider())

    assert provider.authorization_endpoint == f"{ISSUER}/authorize"
    assert provider.issuer == ISSUER
    assert provider.redirect_uri == CALLBACK


@pytest.mark.req("CASE-AUTH-020")
def test_a_discovery_document_of_another_issuer_is_refused() -> None:
    other: dict[str, object] = {**DISCOVERY, "issuer": "https://evil.example"}

    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(provider_answering(other)).provider())


@pytest.mark.parametrize(
    "document",
    [
        {**DISCOVERY, "authorization_endpoint": "http://provider.example.org/authorize"},
        {**DISCOVERY, "authorization_endpoint": 5},
        {key: value for key, value in DISCOVERY.items() if key != "authorization_endpoint"},
    ],
)
def test_an_endpoint_that_is_missing_or_leaves_the_issuers_scheme_is_refused(
    document: dict[str, object],
) -> None:
    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(provider_answering(document)).provider())


def test_the_code_is_exchanged_with_the_clients_secret_in_a_basic_header_and_the_verifier() -> None:
    seen: list[httpx.Request] = []
    adapter = adapter_for(provider_answering(log=seen))

    answer = asyncio.run(adapter.answer_to("the-code", "the-verifier"))

    assert answer.id_token == "the.id.token"  # noqa: S105 - a made-up test value
    assert answer.keys == KEYS
    (token_request,) = (r for r in seen if r.url.path == "/token")
    # RFC 6749, 2.3.1: the identifier and the secret are form-encoded before the Basic encoding.
    expected = base64.b64encode(b"the+client:the+secret%2Fwith%2Bodd+chars").decode()
    assert token_request.headers["authorization"] == f"Basic {expected}"
    body = dict(pair.split("=") for pair in token_request.content.decode().split("&"))
    assert body["grant_type"] == "authorization_code"
    assert body["code"] == "the-code"
    assert body["code_verifier"] == "the-verifier"


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(400, json={"error": "invalid_grant"}),
        httpx.Response(200, json={"access_token": "x"}),
        httpx.Response(200, json={"id_token": ""}),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, content=b"{" + b" " * (300 * 1024) + b"}"),
    ],
)
def test_a_token_endpoint_that_refuses_or_answers_something_unusable_is_a_provider_error(
    answer: httpx.Response,
) -> None:
    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(provider_answering(token=answer)).answer_to("c", "v"))


@pytest.mark.req("CASE-AUTH-019")
def test_a_code_is_never_exchanged_twice_even_when_the_endpoint_fails() -> None:
    seen: list[httpx.Request] = []
    adapter = adapter_for(provider_answering(token=httpx.Response(503), log=seen))

    with pytest.raises(ProviderError):
        asyncio.run(adapter.answer_to("c", "v"))

    assert sum(r.url.path == "/token" for r in seen) == 1


def test_a_discovery_that_fails_twice_is_retried_and_then_answers() -> None:
    attempts: list[int] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) < 3:
            return httpx.Response(503)
        return provider_answering()(request)

    provider = asyncio.run(adapter_for(flaky).provider())

    assert provider.issuer == ISSUER
    assert len(attempts) == 3


def test_a_provider_that_keeps_failing_gives_up_after_three_attempts() -> None:
    attempts: list[int] = []

    def down(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(down).provider())

    assert len(attempts) == 3


def test_a_client_error_of_the_provider_is_not_retried() -> None:
    attempts: list[int] = []

    def refusing(_: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(404)

    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(refusing).provider())

    assert len(attempts) == 1


def test_an_error_never_carries_what_the_provider_answered() -> None:
    answer = httpx.Response(400, json={"error": "the-secret-detail-of-the-provider"})

    with pytest.raises(ProviderError) as raised:
        asyncio.run(adapter_for(provider_answering(token=answer)).answer_to("c", "v"))

    assert "the-secret-detail" not in str(raised.value)
    assert SECRET not in str(raised.value)


# --- Activation by configuration ---------------------------------------------------------------

CONFIGURED = {
    "oidc_issuer": ISSUER,
    "oidc_client_id": CLIENT,
    "oidc_client_secret": SecretStr(SECRET),
    "public_url": "https://app.example.org",
}


def test_no_provider_is_configured_by_default() -> None:
    assert not Settings(environment=Environment.TEST).oidc_is_configured()


def test_a_provider_is_on_when_its_three_settings_and_the_public_address_are_set() -> None:
    assert Settings(environment=Environment.TEST, **CONFIGURED).oidc_is_configured()  # type: ignore[arg-type]


@pytest.mark.parametrize("missing", ["oidc_issuer", "oidc_client_id", "oidc_client_secret"])
def test_a_provider_with_one_of_its_three_settings_missing_stops_the_start(missing: str) -> None:
    configured = {k: v for k, v in CONFIGURED.items() if k != missing}

    with pytest.raises(ValidationError, match="APP_OIDC_ISSUER, APP_OIDC_CLIENT_ID"):
        Settings(environment=Environment.TEST, **configured)  # type: ignore[arg-type]


def test_a_provider_with_no_public_address_stops_the_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A development shell may set the address: the test is about its absence.
    monkeypatch.delenv("APP_PUBLIC_URL", raising=False)
    configured = {k: v for k, v in CONFIGURED.items() if k != "public_url"}

    with pytest.raises(ValidationError, match="APP_PUBLIC_URL"):
        Settings(environment=Environment.TEST, **configured)  # type: ignore[arg-type]


def test_a_provider_without_https_is_refused_in_production_only() -> None:
    plain = {**CONFIGURED, "oidc_issuer": "http://provider.example.org"}

    Settings(environment=Environment.DEVELOPMENT, **plain)  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="https"):
        Settings(environment=Environment.PRODUCTION, **plain)  # type: ignore[arg-type]


@pytest.mark.parametrize("issuer", ["provider.example.org", "ftp://provider", "https://p?x=1", ""])
def test_an_issuer_that_is_not_an_address_is_refused(issuer: str) -> None:
    with pytest.raises(ValidationError, match="APP_OIDC_ISSUER"):
        Settings(environment=Environment.TEST, **{**CONFIGURED, "oidc_issuer": issuer})  # type: ignore[arg-type]


def test_the_secret_never_shows_in_the_settings_representation() -> None:
    assert SECRET not in repr(Settings(environment=Environment.TEST, **CONFIGURED))  # type: ignore[arg-type]


@pytest.mark.req("CONF-AUTH-015")
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/auth/oidc/sign-in"),
        ("POST", "/api/auth/oidc/reauthenticate"),
        ("GET", "/api/auth/oidc/callback?code=c&state=s"),
    ],
)
def test_with_no_provider_configured_the_routes_do_not_exist(
    client: TestClient, method: str, path: str
) -> None:
    proof = {"Origin": "http://testserver", "X-CSRF-Protection": "1"}

    response = client.request(method, path, headers=proof, follow_redirects=False)

    assert response.status_code == httpx.codes.NOT_FOUND
    assert response.json()["code"] == "not_found"
    assert "set-cookie" not in response.headers


def test_the_routes_stay_in_the_contract_whatever_the_configuration() -> None:
    paths = create_app(Settings(environment=Environment.TEST)).openapi()["paths"]

    assert {
        "/api/auth/oidc/sign-in",
        "/api/auth/oidc/reauthenticate",
        "/api/auth/oidc/callback",
    } <= (set(paths))


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_the_statuses_adr_0065_names_are_retried(status: int) -> None:
    attempts: list[int] = []

    def refusing(_: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(status)

    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(refusing).provider())

    assert len(attempts) == ATTEMPTS


@pytest.mark.parametrize("status", [500, 501, 400, 401])
def test_the_other_failing_statuses_are_final(status: int) -> None:
    attempts: list[int] = []

    def refusing(_: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(status)

    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(refusing).provider())

    assert len(attempts) == 1


class Dripping(httpx.AsyncByteStream):
    """An answer that never ends: one byte at a time."""

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            await asyncio.sleep(0.05)
            yield b" "


@pytest.mark.req("CASE-AUTH-019")
def test_a_provider_that_drips_its_answer_is_abandoned_at_the_deadline() -> None:
    # ADR-0065 rule 3: no per-read timeout ever fires here, only the total deadline can end it.
    def slow(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Dripping())

    adapter = OidcAdapter(
        issuer=ISSUER,
        client_id=CLIENT,
        client_secret=SECRET,
        redirect_uri=CALLBACK,
        client=httpx.AsyncClient(transport=httpx.MockTransport(slow), timeout=httpx.Timeout(0.2)),
    )
    started = time.monotonic()

    with pytest.raises(ProviderError):
        asyncio.run(adapter.provider())

    assert time.monotonic() - started < 3


@pytest.mark.parametrize("keys", [{"keys": "no"}, {"nokeys": []}])
def test_a_key_set_that_is_not_one_is_a_provider_error(keys: dict[str, object]) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/jwks":
            return httpx.Response(200, json=keys)
        return provider_answering()(request)

    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(handle).answer_to("c", "v"))


def test_an_endpoint_that_is_not_an_address_is_a_provider_error() -> None:
    document = {**DISCOVERY, "authorization_endpoint": "https://[bad"}

    with pytest.raises(ProviderError):
        asyncio.run(adapter_for(provider_answering(document)).provider())
