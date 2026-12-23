"""The pure decisions of the OIDC adapter: the authorization request and the identity token's checks.

These tokens are signed here, with keys made here, to reach each refusal exactly. The backend's
tests run the same checks on tokens a real provider (a container) signed.
"""

import datetime as dt
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge  # type: ignore[import-untyped]
from foundation_auth.oidc import (
    CLOCK_LEEWAY,
    Expected,
    Identity,
    Provider,
    Purpose,
    Refusal,
    StartedExchange,
    TokenRefused,
    authorization_url,
    check_recent_authentication,
    validate_id_token,
)
from joserfc import jwt
from joserfc.jwk import ECKey, KeySet, OctKey, RSAKey

ISSUER = "https://provider.example.org"
CLIENT = "the-client"
NONCE = "n" * 43
NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.UTC)
KEY = RSAKey.generate_key(2048, parameters={"kid": "k1"})
OTHER_KEY = RSAKey.generate_key(2048, parameters={"kid": "k1"})
EC_KEY = ECKey.generate_key("P-256", parameters={"kid": "k2"})
KEYS: dict[str, Any] = dict(KeySet([KEY, EC_KEY]).as_dict(private=False))
EXPECTED = Expected(issuer=ISSUER, client_id=CLIENT, nonce=NONCE, now=NOW)
PROVIDER = Provider(
    issuer=ISSUER,
    client_id=CLIENT,
    authorization_endpoint=f"{ISSUER}/authorize",
    redirect_uri="https://app.example.org/api/auth/oidc/callback",
)
STARTED = StartedExchange(state="s" * 43, nonce=NONCE, code_verifier="v" * 43, browser="b" * 43)


def instant(moment: dt.datetime) -> int:
    return int(moment.timestamp())


def claims(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "iss": ISSUER,
        "aud": CLIENT,
        "sub": "subject-1",
        "exp": instant(NOW + dt.timedelta(hours=1)),
        "nonce": NONCE,
        "email": "ada@example.org",
    }
    return {**base, **changes}


def signed(payload: dict[str, object], key: RSAKey | ECKey = KEY, alg: str = "RS256") -> str:
    return jwt.encode({"alg": alg, "kid": key.kid}, payload, key)


def refusal_of(token: str, keys: dict[str, Any] = KEYS) -> Refusal:
    outcome = validate_id_token(token, keys, EXPECTED)
    assert isinstance(outcome, TokenRefused), outcome
    return outcome.reason


# --- The authorization request -----------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-019")
def test_the_authorization_request_asks_for_the_code_flow_with_a_query_return_and_s256() -> None:
    address = authorization_url(PROVIDER, STARTED, Purpose.SIGN_IN, dt.timedelta(minutes=10))

    parts = urlsplit(address)
    asked = {name: values[0] for name, values in parse_qs(parts.query).items()}
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{ISSUER}/authorize"
    assert asked == {
        "response_type": "code",
        "response_mode": "query",
        "client_id": CLIENT,
        "redirect_uri": PROVIDER.redirect_uri,
        "scope": "openid email",
        "state": STARTED.state,
        "nonce": NONCE,
        "code_challenge": create_s256_code_challenge(STARTED.code_verifier),
        "code_challenge_method": "S256",
    }


@pytest.mark.req("CASE-AUTH-019")
def test_a_reauthentication_also_asks_for_a_new_sign_in_no_older_than_the_maximum_age() -> None:
    address = authorization_url(PROVIDER, STARTED, Purpose.REAUTHENTICATE, dt.timedelta(minutes=10))

    asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
    assert asked["prompt"] == "login"
    assert asked["max_age"] == "600"


@pytest.mark.req("CASE-AUTH-028")
def test_the_linking_of_a_provider_asks_for_a_new_sign_in_too() -> None:
    address = authorization_url(PROVIDER, STARTED, Purpose.LINK, dt.timedelta(minutes=10))

    asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
    assert asked["prompt"] == "login"
    assert asked["max_age"] == "600"


@pytest.mark.req("CASE-AUTH-027")
@pytest.mark.parametrize("claim", ["true", 1, None, "yes"])
def test_only_the_boolean_true_makes_an_address_verified_and_it_stays_a_claim(
    claim: object,
) -> None:
    outcome = validate_id_token(signed(claims(email_verified=claim)), KEYS, EXPECTED)

    assert isinstance(outcome, Identity)
    assert outcome.email_verified is False


@pytest.mark.req("CASE-AUTH-019")
def test_an_authorization_endpoint_that_has_a_query_keeps_it() -> None:
    provider = Provider(
        issuer=ISSUER,
        client_id=CLIENT,
        authorization_endpoint=f"{ISSUER}/authorize?tenant=a",
        redirect_uri=PROVIDER.redirect_uri,
    )

    address = authorization_url(provider, STARTED, Purpose.SIGN_IN, dt.timedelta(minutes=10))

    assert parse_qs(urlsplit(address).query)["tenant"] == ["a"]
    assert address.count("?") == 1


# --- The identity token ------------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize(("key", "alg"), [(KEY, "RS256"), (EC_KEY, "ES256")])
def test_a_token_that_checks_out_gives_the_subject_and_the_claimed_address(
    key: RSAKey | ECKey, alg: str
) -> None:
    outcome = validate_id_token(
        signed(claims(auth_time=1000, email_verified=True), key, alg), KEYS, EXPECTED
    )

    assert outcome == Identity(
        subject="subject-1",
        email="ada@example.org",
        email_verified=True,
        auth_time=dt.datetime.fromtimestamp(1000, dt.UTC),
    )


@pytest.mark.req("CASE-AUTH-020")
def test_a_token_signed_by_another_key_is_refused_for_its_signature() -> None:
    assert refusal_of(signed(claims(), OTHER_KEY)) is Refusal.SIGNATURE


@pytest.mark.req("CASE-AUTH-020")
def test_a_token_whose_payload_was_changed_is_refused_for_its_signature() -> None:
    head, _, signature = signed(claims()).split(".")
    forged = signed(claims(sub="someone-else")).split(".")[1]

    assert refusal_of(f"{head}.{forged}.{signature}") is Refusal.SIGNATURE


@pytest.mark.req("CASE-AUTH-020")
def test_a_symmetric_algorithm_and_no_algorithm_are_never_accepted() -> None:
    secret = OctKey.import_key("a-shared-secret-of-sufficient-length-32")
    symmetric = jwt.encode({"alg": "HS256", "kid": "k1"}, claims(), secret)
    unsigned = "eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4In0."

    assert refusal_of(symmetric) is Refusal.MALFORMED
    assert refusal_of(unsigned) is Refusal.MALFORMED


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize("token", ["", "not-a-token", "a.b.c", "a.b"])
def test_what_is_not_a_signed_token_is_refused(token: str) -> None:
    assert refusal_of(token) is Refusal.MALFORMED


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize("keys", [{"keys": "nope"}, {"nokeys": []}, {"keys": [5]}])
def test_a_key_set_that_cannot_be_read_refuses_the_token(keys: dict[str, Any]) -> None:
    assert refusal_of(signed(claims()), keys) is Refusal.MALFORMED


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize("issuer", ["https://evil.example", ISSUER + "/", None, 7])
def test_a_token_of_another_issuer_is_refused(issuer: object) -> None:
    assert refusal_of(signed(claims(iss=issuer))) is Refusal.ISSUER


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize(
    "extra",
    [
        {"aud": "someone-else"},
        {"aud": ["someone-else"]},
        {"aud": []},
        {"aud": None},
        {"aud": 5},
        # Several audiences: the authorized party must be us.
        {"aud": [CLIENT, "another"]},
        {"aud": [CLIENT, "another"], "azp": "another"},
        {"aud": CLIENT, "azp": "another"},
    ],
)
def test_a_token_for_another_audience_is_refused(extra: dict[str, object]) -> None:
    assert refusal_of(signed(claims(**extra))) is Refusal.AUDIENCE


@pytest.mark.req("CASE-AUTH-020")
def test_a_token_for_several_audiences_with_us_as_authorized_party_is_accepted() -> None:
    token = signed(claims(aud=[CLIENT, "another"], azp=CLIENT))

    assert isinstance(validate_id_token(token, KEYS, EXPECTED), Identity)


@pytest.mark.req("CASE-AUTH-020")
def test_an_expired_token_is_refused_after_a_minute_of_leeway() -> None:
    expired_at = NOW - dt.timedelta(seconds=1) - CLOCK_LEEWAY
    just_inside = NOW + dt.timedelta(seconds=1) - CLOCK_LEEWAY

    assert refusal_of(signed(claims(exp=instant(expired_at)))) is Refusal.EXPIRED
    assert isinstance(
        validate_id_token(signed(claims(exp=instant(just_inside))), KEYS, EXPECTED), Identity
    )


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize("exp", [None, "tomorrow", True, "1797397939"])
def test_a_token_with_no_usable_expiry_is_refused(exp: object) -> None:
    payload = claims()
    del payload["exp"]
    if exp is not None:
        payload["exp"] = exp

    assert refusal_of(signed(payload)) is Refusal.EXPIRED


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize("nonce", ["another-nonce", "", None])
def test_a_token_with_another_nonce_or_none_is_refused(nonce: object) -> None:
    payload = claims()
    if nonce is None:
        del payload["nonce"]
    else:
        payload["nonce"] = nonce

    assert refusal_of(signed(payload)) is Refusal.NONCE


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize("subject", ["", None, 12, "x" * 256])
def test_a_token_with_no_usable_subject_is_refused(subject: object) -> None:
    payload = claims()
    payload["sub"] = subject
    if subject is None:
        del payload["sub"]

    assert refusal_of(signed(payload)) is Refusal.SUBJECT


@pytest.mark.req("CASE-AUTH-020")
def test_the_address_is_only_a_claim_and_may_be_absent() -> None:
    payload = claims()
    del payload["email"]

    outcome = validate_id_token(signed(payload), KEYS, EXPECTED)

    assert outcome == Identity(
        subject="subject-1", email=None, email_verified=False, auth_time=None
    )


# --- Recent authentication ---------------------------------------------------------------------

STARTED_AT = NOW - dt.timedelta(seconds=30)
MAX_AGE = dt.timedelta(minutes=10)


def identity_with(auth_time: dt.datetime | None) -> Identity:
    return Identity(subject="subject-1", email=None, email_verified=False, auth_time=auth_time)


def verdict(auth_time: dt.datetime | None) -> TokenRefused | None:
    return check_recent_authentication(
        identity_with(auth_time), exchange_created_at=STARTED_AT, now=NOW, max_age=MAX_AGE
    )


@pytest.mark.req("CASE-AUTH-022")
def test_a_token_with_no_authentication_time_does_not_count() -> None:
    assert verdict(None) == TokenRefused(Refusal.AUTH_TIME_MISSING)


@pytest.mark.req("CASE-AUTH-022")
@pytest.mark.parametrize(
    "auth_time",
    [
        # Before we asked: the provider reused an older login.
        STARTED_AT - CLOCK_LEEWAY - dt.timedelta(seconds=1),
        # As old as the maximum age, or older.
        NOW - MAX_AGE,
        NOW - dt.timedelta(days=1),
        # In the future beyond the leeway.
        NOW + CLOCK_LEEWAY + dt.timedelta(seconds=1),
    ],
)
def test_an_old_or_future_authentication_does_not_count(auth_time: dt.datetime) -> None:
    assert verdict(auth_time) == TokenRefused(Refusal.AUTH_TIME_OLD)


@pytest.mark.req("CASE-AUTH-022")
@pytest.mark.parametrize(
    "auth_time",
    [
        STARTED_AT - CLOCK_LEEWAY,
        STARTED_AT,
        NOW - dt.timedelta(seconds=1),
        NOW,
        NOW + CLOCK_LEEWAY,
    ],
)
def test_an_authentication_since_we_asked_and_within_the_age_counts(auth_time: dt.datetime) -> None:
    assert verdict(auth_time) is None
