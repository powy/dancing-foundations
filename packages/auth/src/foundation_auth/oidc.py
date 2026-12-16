"""The generic OpenID Connect adapter: sign in, and re-authenticate, through an external provider
(ADR-0017, ADR-0070, ADR-0018).

The package decides and stores; it calls nobody. The application's adapter makes the network calls
(discovery, the token endpoint, the provider's keys) and hands what came back to the functions
here. What this module holds:

- the authorization request (`authorization_url`), with `state`, `nonce` and a PKCE challenge, and
  the response mode `query`, so the return is a plain `GET` (ADR-0017);
- the short-lived server-side record of an exchange (`begin_exchange`, `consume_exchange`), never
  the session cookie: the `state` is stored hashed and consumed by one statement, so a replayed
  return finds nothing;
- the checks of the identity token (`validate_id_token`): signature, issuer, audience, expiry,
  nonce and subject, each refusal with its reason, and `check_recent_authentication` for the
  `auth_time` of a re-authentication, which fails closed (a token without it does not count);
- the two outcomes that touch accounts: `record_oidc_sign_in` and `record_oidc_reauthentication`.

An address a provider announces never proves ownership of an account (ADR-0017, "Account
linking"): a sign-in finds the account by issuer and subject only, and an unknown subject signs
nobody in and creates and links nothing, whatever address and `email_verified` it carries.

The services receive the session of the caller's transaction and never commit (ADR-0072).
"""

import datetime as dt
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, Literal, cast
from urllib.parse import urlencode

from authlib.oauth2.rfc7636 import create_s256_code_challenge  # type: ignore[import-untyped]
from joserfc import jwt
from joserfc.errors import BadSignatureError, JoseError
from joserfc.jwk import KeySet, KeySetSerialization
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.reauthentication import (
    REAUTHENTICATED,
    REAUTHENTICATION_FAILED,
    Reauthenticated,
    ReauthenticationRefused,
)
from foundation_auth.session_store import StartedSession, end_session, start_session
from foundation_auth.sign_in import (
    SIGN_IN_FAILED,
    SIGN_IN_SUCCEEDED,
    Occasion,
    OpenSession,
)
from foundation_auth.sign_up import ACCOUNT_ACTOR, ACCOUNT_TARGET, ACTIVE
from foundation_auth.tables import accounts, auth_events, oidc_exchanges, sessions, sign_in_methods
from foundation_auth.tokens import hash_token, issue_token

OIDC_METHOD_DETAILS: Final = {"method": "oidc"}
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
    if purpose is Purpose.REAUTHENTICATE:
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


async def begin_exchange(
    session: AsyncSession,
    *,
    purpose: Purpose,
    session_id: uuid.UUID | None,
    now: dt.datetime,
) -> StartedExchange:
    """Store a new exchange; a re-authentication names the session it starts from."""
    state = issue_token()
    nonce = issue_token().value
    code_verifier = issue_token().value
    await session.execute(
        insert(oidc_exchanges).values(
            state_hash=state.token_hash,
            purpose=purpose.value,
            nonce=nonce,
            code_verifier=code_verifier,
            session_id=session_id,
            created_at=now,
            expires_at=now + EXCHANGE_LIFETIME,
        )
    )
    return StartedExchange(state=state.value, nonce=nonce, code_verifier=code_verifier)


@dataclass(frozen=True)
class Exchange:
    """An exchange found at the return, now consumed."""

    purpose: Purpose
    nonce: str
    code_verifier: str = field(repr=False)
    session_id: uuid.UUID | None
    created_at: dt.datetime


async def consume_exchange(
    session: AsyncSession, state_value: str, now: dt.datetime
) -> Exchange | None:
    """The exchange a returned `state` stands for, consumed by the same statement, or `None`.

    `None` is a `state` that is unknown, malformed, expired or already used: the return is
    refused whatever the reason (ADR-0017).
    """
    state_hash = hash_token(state_value)
    if state_hash is None:
        return None
    row = (
        await session.execute(
            update(oidc_exchanges)
            .where(
                oidc_exchanges.c.state_hash == state_hash,
                oidc_exchanges.c.consumed_at.is_(None),
                oidc_exchanges.c.expires_at > now,
            )
            .values(consumed_at=now)
            .returning(
                oidc_exchanges.c.purpose,
                oidc_exchanges.c.nonce,
                oidc_exchanges.c.code_verifier,
                oidc_exchanges.c.session_id,
                oidc_exchanges.c.created_at,
            )
        )
    ).first()
    if row is None:
        return None
    return Exchange(
        purpose=Purpose(row.purpose),
        nonce=row.nonce,
        code_verifier=row.code_verifier,
        session_id=row.session_id,
        created_at=row.created_at,
    )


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
    except JoseError as error:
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


async def _write_event(
    session: AsyncSession,
    occasion: Occasion,
    action: str,
    account_id: uuid.UUID | None,
) -> None:
    await session.execute(
        insert(auth_events).values(
            id=uuid.uuid7(),
            occurred_at=occasion.now,
            actor_type=ACCOUNT_ACTOR,
            actor_id=account_id,
            action=action,
            target_type=ACCOUNT_TARGET,
            target_id=account_id,
            details=OIDC_METHOD_DETAILS,
            request_id=occasion.request_id,
        )
    )


async def record_oidc_refused(session: AsyncSession, purpose: Purpose, occasion: Occasion) -> None:
    """Write the log line of a return that was refused before any account was looked at: a
    `state` that is not ours, a provider that failed, a token that did not check out. Nobody is
    named: the person is not known until the token is."""
    action = SIGN_IN_FAILED if purpose is Purpose.SIGN_IN else REAUTHENTICATION_FAILED
    await _write_event(session, occasion, action, None)


@dataclass(frozen=True)
class OidcSignedIn:
    account_id: uuid.UUID
    started: StartedSession


@dataclass(frozen=True)
class OidcNotSignedIn:
    """No sign-in: the subject is unknown, or its account may not sign in.

    An unknown subject is not an account to create or to link, even when its address is one an
    account has (ADR-0017); the caller sends the person back to sign in another way.
    """

    reason: Literal["unknown_subject", "account_unavailable"]


async def record_oidc_sign_in(
    session: AsyncSession,
    *,
    issuer: str,
    identity: Identity,
    occasion: Occasion,
    opening: OpenSession,
) -> OidcSignedIn | OidcNotSignedIn:
    """Sign in the account that holds the sign-in method `(issuer, subject)`, or nobody.

    Found by issuer and subject only: the address of `identity` is not read. The session the
    request carried is ended (rotation at sign-in, ADR-0018).
    """
    row = (
        await session.execute(
            select(accounts.c.id, accounts.c.status)
            .join(sign_in_methods, sign_in_methods.c.account_id == accounts.c.id)
            .where(
                sign_in_methods.c.issuer == issuer, sign_in_methods.c.subject == identity.subject
            )
        )
    ).first()
    if row is None:
        await _write_event(session, occasion, SIGN_IN_FAILED, None)
        return OidcNotSignedIn("unknown_subject")
    if row.status != ACTIVE:
        await _write_event(session, occasion, SIGN_IN_FAILED, row.id)
        return OidcNotSignedIn("account_unavailable")
    if opening.previous_token is not None:
        await end_session(session, opening.previous_token)
    started = await start_session(
        session, account_id=row.id, now=occasion.now, lifetimes=opening.lifetimes
    )
    await _write_event(session, occasion, SIGN_IN_SUCCEEDED, row.id)
    return OidcSignedIn(account_id=row.id, started=started)


async def record_oidc_reauthentication(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    issuer: str,
    identity: Identity,
    occasion: Occasion,
) -> Reauthenticated | ReauthenticationRefused:
    """Set `reauthenticated_at` of the session the exchange started from, when the provider
    returned the subject of one of that account's sign-in methods; refuse another subject.

    One statement checks the session is usable and the subject is the account's, so a return for
    another subject changes nothing (ADR-0070).
    """
    owner = await session.scalar(select(sessions.c.account_id).where(sessions.c.id == session_id))
    proven = await session.scalar(
        update(sessions)
        .where(
            sessions.c.id == session_id,
            sessions.c.revoked_at.is_(None),
            sessions.c.expires_at > occasion.now,
            select(sign_in_methods.c.id)
            .where(
                sign_in_methods.c.account_id == sessions.c.account_id,
                sign_in_methods.c.issuer == issuer,
                sign_in_methods.c.subject == identity.subject,
            )
            .exists(),
        )
        .values(reauthenticated_at=occasion.now)
        .returning(sessions.c.id)
    )
    if proven is None:
        await _write_event(session, occasion, REAUTHENTICATION_FAILED, owner)
        return ReauthenticationRefused()
    await _write_event(session, occasion, REAUTHENTICATED, owner)
    return Reauthenticated(at=occasion.now)
