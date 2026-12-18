"""The one adapter of the external identity provider (ADR-0017, ADR-0065, rule 6).

It makes the three calls a sign-in needs and nothing else: the provider's discovery document, its
keys, and the exchange of the authorization code at its token endpoint. It decides nothing about
accounts: what came back is handed to `foundation_auth.oidc`, which checks it.

Each call has an explicit timeout. The two reads are retried a bounded number of times when the
network fails or the provider answers `5xx`; the exchange of the code is never retried, since a
code is single-use and a second try would only fail. No call runs inside a transaction (rule 4):
the route reads, closes its block, calls, then opens a second block to write.

What the provider answered is never copied into an error or a log line (ADR-0083, rule 9): a
failure is `ProviderError`, with a fixed message.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from urllib.parse import quote_plus, urlsplit

import httpx
import stamina
from foundation_auth.oidc import Provider

logger = logging.getLogger(__name__)

DISCOVERY_PATH = "/.well-known/openid-configuration"
ATTEMPTS = 3
# Past this many bytes an answer is not a discovery document, a key set or a token response.
MAX_ANSWER_BYTES = 256 * 1024


class ProviderError(Exception):
    """The provider could not be reached, or answered something that cannot be used."""


@dataclass(frozen=True)
class ProviderAnswer:
    """What the return from the provider gives us to check: the identity token, and the keys."""

    id_token: str = field(repr=False)
    keys: dict[str, object]


# The statuses a read is retried on (ADR-0065 rule 4); any other refusal is final.
RETRIED_STATUSES = frozenset({429, 502, 503, 504})
# One call to the adapter (its `asyncio.timeout` is the bound), every attempt and wait together, lasts at most this many times the
# timeout of one request (ADR-0065 rule 3): a provider that drips bytes cannot hold a request.
DEADLINE_FACTOR = 3


def _is_transient(error: BaseException) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in RETRIED_STATUSES
    return isinstance(error, httpx.TransportError)


class OidcAdapter:
    def __init__(
        self,
        *,
        issuer: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        client: httpx.AsyncClient,
    ) -> None:
        self._issuer = issuer
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._client = client
        self._deadline = DEADLINE_FACTOR * (client.timeout.read or 5.0)

    async def close(self) -> None:
        await self._client.aclose()

    async def _discovery(self) -> dict[str, object]:
        document = await self._get_json(self._issuer.rstrip("/") + DISCOVERY_PATH)
        # OpenID Connect Discovery 4.3: the issuer of the document is the one asked for.
        if document.get("issuer") != self._issuer:
            raise ProviderError("the provider's discovery document names another issuer")
        return document

    def _endpoint(self, document: dict[str, object], name: str) -> str:
        value = document.get(name)
        try:
            usable = (
                isinstance(value, str) and urlsplit(value).scheme == urlsplit(self._issuer).scheme
            )
        except ValueError:
            usable = False
        if not usable or not isinstance(value, str):
            raise ProviderError("the provider's discovery document has no usable " + name)
        return value

    async def provider(self) -> Provider:
        """The provider as the authorization request needs it."""
        try:
            async with asyncio.timeout(self._deadline):
                return await self._provider()
        except TimeoutError:
            raise ProviderError("the provider took too long") from None

    async def _provider(self) -> Provider:
        document = await self._discovery()
        return Provider(
            issuer=self._issuer,
            client_id=self._client_id,
            authorization_endpoint=self._endpoint(document, "authorization_endpoint"),
            redirect_uri=self._redirect_uri,
        )

    async def answer_to(self, code: str, code_verifier: str) -> ProviderAnswer:
        """Exchange the authorization code for the identity token, and read the provider's keys."""
        try:
            async with asyncio.timeout(self._deadline):
                return await self._answer_to(code, code_verifier)
        except TimeoutError:
            raise ProviderError("the provider took too long") from None

    async def _answer_to(self, code: str, code_verifier: str) -> ProviderAnswer:
        document = await self._discovery()
        token_endpoint = self._endpoint(document, "token_endpoint")
        jwks_uri = self._endpoint(document, "jwks_uri")
        try:
            response = await self._client.post(
                token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self._redirect_uri,
                    "code_verifier": code_verifier,
                },
                # client_secret_basic, the form-encoded values of RFC 6749, 2.3.1.
                auth=httpx.BasicAuth(quote_plus(self._client_id), quote_plus(self._client_secret)),
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            body = _json_object(response)
        except httpx.HTTPError:
            logger.warning("the identity provider refused or failed the exchange of a code")
            raise ProviderError("the provider's token endpoint failed") from None
        id_token = body.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise ProviderError("the provider's token response holds no identity token")
        keys = await self._get_json(jwks_uri)
        if not isinstance(keys.get("keys"), list):
            raise ProviderError("the provider's key set is not a key set")
        return ProviderAnswer(id_token=id_token, keys=keys)

    @stamina.retry(on=_is_transient, attempts=ATTEMPTS, timeout=None)
    async def _fetch(self, address: str) -> httpx.Response:
        response = await self._client.get(address, headers={"Accept": "application/json"})
        response.raise_for_status()
        return response

    async def _get_json(self, address: str) -> dict[str, object]:
        try:
            return _json_object(await self._fetch(address))
        except httpx.HTTPError:
            logger.warning("the identity provider could not be read")
            raise ProviderError("the provider could not be read") from None


def _json_object(response: httpx.Response) -> dict[str, object]:
    if len(response.content) > MAX_ANSWER_BYTES:
        raise ProviderError("the provider's answer is too large")
    try:
        body = response.json()
    except ValueError:
        raise ProviderError("the provider's answer is not JSON") from None
    if not isinstance(body, dict):
        raise ProviderError("the provider's answer is not a JSON object")
    return body


def create_adapter(
    *, issuer: str, client_id: str, client_secret: str, redirect_uri: str, timeout_seconds: float
) -> OidcAdapter:
    """The adapter, with its one HTTP client: closed at shutdown by the application's lifespan."""
    return OidcAdapter(
        issuer=issuer,
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        client=httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=10),
            # A redirect from the provider's endpoints would leave the address we chose.
            follow_redirects=False,
        ),
    )
