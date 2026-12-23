"""The generic OpenID Connect adapter: the decisions (ADR-0017, ADR-0070, ADR-0018).

The package decides and stores; it calls nobody. The application's adapter makes the network calls
(discovery, the token endpoint, the provider's keys) and hands what came back to the functions
here and in `oidc_store`. This module is pure, with no database:

- the authorization request (`authorization_url`), with `state`, `nonce` and a PKCE challenge, and
  the response mode `query`, so the return is a plain `GET` (ADR-0017);
- the checks of the identity token (`validate_id_token`): signature, issuer, audience, expiry,
  nonce and subject, each refusal with its reason, and `check_recent_authentication` for the
  `auth_time` of a re-authentication, which fails closed (a token without it does not count).

`oidc_store` holds the statements: the short-lived server-side record of an exchange, and the two
outcomes that touch accounts. An address a provider announces never proves ownership of an account
(ADR-0017, "Account linking"): a sign-in finds the account by issuer and subject only.
"""

import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, cast
from urllib.parse import urlencode

from authlib.oauth2.rfc7636 import create_s256_code_challenge  # type: ignore[import-untyped]
from joserfc import jwt
from joserfc.errors import BadSignatureError, JoseError
from joserfc.jwk import KeySet, KeySetSerialization

# How long the person has to come back from the provider (a login form, a second factor).
EXCHANGE_LIFETIME: Final = dt.timedelta(minutes=10)
SCOPE: Final = "openid email"
# The difference between two clocks that is not held against the provider.
CLOCK_LEEWAY: Final = dt.timedelta(seconds=60)
# Only asymmetric algorithms: a symmetric one would make the client's secret a signing key, and
# `none` is never in the list.
ALGORITHMS: Final = [
    "RS256",
    "RS384",
    "RS512",
    "ES256",
    "ES384",
    "ES512",
    "PS256",
    "PS384",
    "PS512",
    "EdDSA",
]


class Purpose(StrEnum):
    SIGN_IN = "sign_in"
    REAUTHENTICATE = "reauthenticate"
    LINK = "link"


@dataclass(frozen=True)
class Provider:
    """What the application configured for the provider, and what its discovery document says."""

    issuer: str
    client_id: str
    authorization_endpoint: str
    redirect_uri: str


def authorization_url(
    provider: Provider, started: StartedExchange, purpose: Purpose, max_age: dt.timedelta
) -> str:
    """The address the browser is sent to.

    A re-authentication asks for a real sign-in again (`prompt=login`) and for an
    authentication no older than `max_age`; whether the provider honors both is checked on
    return, from `auth_time` (ADR-0070, point 1).
    """
    parameters = {
        "response_type": "code",
        "response_mode": "query",
        "client_id": provider.client_id,
        "redirect_uri": provider.redirect_uri,
        "scope": SCOPE,
        "state": started.state,
        "nonce": started.nonce,
        "code_challenge": create_s256_code_challenge(started.code_verifier),
        "code_challenge_method": "S256",
    }
    if purpose is not Purpose.SIGN_IN:
        parameters["prompt"] = "login"
        parameters["max_age"] = str(int(max_age.total_seconds()))
    separator = "&" if "?" in provider.authorization_endpoint else "?"
    return provider.authorization_endpoint + separator + urlencode(parameters)


@dataclass(frozen=True)
class StartedExchange:
    """The values of a new exchange: `state` goes to the browser, the others stay on the server."""

    state: str
    nonce: str
    code_verifier: str = field(repr=False)
    # Held by the browser that started the exchange, in a cookie of its own: the return must carry
    # it, so a return address handed to another browser signs nobody in (login CSRF).
    browser: str = field(repr=False)


class Refusal(StrEnum):
    """Why an identity token was refused. Logged, never sent to the browser."""

    MALFORMED = "malformed"
    SIGNATURE = "signature"
    ISSUER = "issuer"
    AUDIENCE = "audience"
    EXPIRED = "expired"
    NONCE = "nonce"
    SUBJECT = "subject"
    AUTH_TIME_MISSING = "auth_time_missing"
    AUTH_TIME_OLD = "auth_time_old"


@dataclass(frozen=True)
class TokenRefused:
    reason: Refusal


@dataclass(frozen=True)
class Identity:
    """Who the provider says the person is. The address is a claim, not a proof (ADR-0017)."""

    subject: str
    email: str | None
    # The provider's `email_verified` claim: true only for the boolean `true`. Still a claim.
    email_verified: bool
    auth_time: dt.datetime | None


@dataclass(frozen=True)
class Expected:
    """What the token must say, from our own configuration and the exchange."""

    issuer: str
    client_id: str
    nonce: str
    now: dt.datetime


def _instant(value: object) -> dt.datetime | None:
    # A bool is an int in Python, and no claim is a date when it is `true`.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return dt.datetime.fromtimestamp(value, dt.UTC)
    except OverflowError, OSError, ValueError:
        return None


def _audience_refusal(claims: dict[str, object], client_id: str) -> Refusal | None:
    audience = claims.get("aud")
    audiences = [audience] if isinstance(audience, str) else audience
    if not isinstance(audiences, list) or client_id not in audiences:
        return Refusal.AUDIENCE
    # OpenID Connect Core 3.1.3.7: with several audiences, the authorized party is us.
    if len(audiences) > 1 and claims.get("azp") != client_id:
        return Refusal.AUDIENCE
    if "azp" in claims and claims["azp"] != client_id:
        return Refusal.AUDIENCE
    return None


def validate_id_token(
    token: str, keys: dict[str, object], expected: Expected
) -> Identity | TokenRefused:
    """Check an identity token against the provider's keys and what we expect of it.

    `keys` is the provider's JWK Set document. The refusals, in the order they are checked:
    a token that is not a signed token, a signature no key of the set makes, the issuer, the
    audience, the expiry, the nonce and the subject.
    """
    try:
        decoded = jwt.decode(
            token, KeySet.import_key_set(cast(KeySetSerialization, keys)), algorithms=ALGORITHMS
        )
    except (JoseError, KeyError, TypeError, ValueError) as error:
        # A key set that cannot be read, a header with no usable algorithm and a token that is
        # not a JWT are the provider's or the sender's fault: refused like a bad signature.
        return TokenRefused(
            Refusal.SIGNATURE if isinstance(error, BadSignatureError) else Refusal.MALFORMED
        )
    claims: dict[str, object] = dict(decoded.claims)
    if claims.get("iss") != expected.issuer:
        return TokenRefused(Refusal.ISSUER)
    audience_refusal = _audience_refusal(claims, expected.client_id)
    if audience_refusal is not None:
        return TokenRefused(audience_refusal)
    expires_at = _instant(claims.get("exp"))
    if expires_at is None or expires_at + CLOCK_LEEWAY <= expected.now:
        return TokenRefused(Refusal.EXPIRED)
    # A nonce the exchange did not make, or none: a replay of another sign-in's token.
    if claims.get("nonce") != expected.nonce:
        return TokenRefused(Refusal.NONCE)
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        return TokenRefused(Refusal.SUBJECT)
    email = claims.get("email")
    return Identity(
        subject=subject,
        email=email if isinstance(email, str) else None,
        email_verified=claims.get("email_verified") is True,
        auth_time=_instant(claims.get("auth_time")),
    )


def check_recent_authentication(
    identity: Identity,
    *,
    exchange_created_at: dt.datetime,
    now: dt.datetime,
    max_age: dt.timedelta,
) -> TokenRefused | None:
    """Whether the person really authenticated again, since we asked, within `max_age`.

    Not every provider honors `max_age` or returns `auth_time` (ADR-0017): a token without it,
    or with one older than the request or than `max_age`, does not count, and the flow falls
    back to the code sent by email (ADR-0070).
    """
    if identity.auth_time is None:
        return TokenRefused(Refusal.AUTH_TIME_MISSING)
    too_old = identity.auth_time < exchange_created_at - CLOCK_LEEWAY
    too_late = now - identity.auth_time >= max_age
    in_the_future = identity.auth_time > now + CLOCK_LEEWAY
    if too_old or too_late or in_the_future:
        return TokenRefused(Refusal.AUTH_TIME_OLD)
    return None
