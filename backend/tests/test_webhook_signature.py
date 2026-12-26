"""The signature of an incoming webhook, and the refusals of its route that need no database (ADR-0066).

The fixtures are signed here, in the provider's format, so a change to the scheme fails these tests
before it fails a real delivery.
"""

import base64
import datetime as dt
import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.webhook_signature import (
    SignatureRefused,
    VerifiedDelivery,
    decode_webhook_secret,
    sign,
    verify,
)
from app.main import create_app

NOW = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.UTC)
TIMESTAMP = str(int(NOW.timestamp()))
KEY = b"a-test-signing-key"
OTHER_KEY = b"the-key-after-rotation"
BODY = b'{"type":"email.bounced"}'
ID = "msg_2abc"


def secret_of(key: bytes) -> str:
    return "whsec_" + base64.b64encode(key).decode("ascii")


def headers(
    signature: str, *, prefix: str = "svix-", delivery_id: str = ID, timestamp: str = TIMESTAMP
) -> dict[str, str]:
    return {
        f"{prefix}id": delivery_id,
        f"{prefix}timestamp": timestamp,
        f"{prefix}signature": signature,
    }


def test_a_correct_signature_is_accepted_under_either_header_prefix() -> None:
    signature = sign(KEY, ID, TIMESTAMP, BODY)

    for prefix in ("svix-", "webhook-"):
        outcome = verify([KEY], headers(signature, prefix=prefix), BODY, NOW)
        assert outcome == VerifiedDelivery(delivery_id=ID, sent_at=NOW)


def test_a_body_changed_by_one_byte_is_refused() -> None:
    signature = sign(KEY, ID, TIMESTAMP, BODY)

    assert verify([KEY], headers(signature), BODY + b" ", NOW) == SignatureRefused()


def test_another_identifier_or_timestamp_is_refused() -> None:
    signature = sign(KEY, ID, TIMESTAMP, BODY)

    assert (
        verify([KEY], headers(signature, delivery_id="msg_other"), BODY, NOW) == SignatureRefused()
    )
    later = str(int(NOW.timestamp()) + 1)
    assert verify([KEY], headers(signature, timestamp=later), BODY, NOW) == SignatureRefused()


@pytest.mark.parametrize("offset_seconds", [-301, 301])
def test_a_timestamp_outside_the_tolerance_is_refused_in_both_directions(
    offset_seconds: int,
) -> None:
    timestamp = str(int(NOW.timestamp()) + offset_seconds)
    signature = sign(KEY, ID, timestamp, BODY)

    assert verify([KEY], headers(signature, timestamp=timestamp), BODY, NOW) == SignatureRefused()


def test_a_timestamp_at_the_edge_of_the_tolerance_is_accepted() -> None:
    timestamp = str(int(NOW.timestamp()) - 300)
    signature = sign(KEY, ID, timestamp, BODY)

    assert isinstance(
        verify([KEY], headers(signature, timestamp=timestamp), BODY, NOW), VerifiedDelivery
    )


@pytest.mark.parametrize("timestamp", ["", "abc", "-5", "1e9", "99999999999999999999", " 1"])
def test_a_timestamp_that_is_not_plain_digits_is_refused(timestamp: str) -> None:
    signature = sign(KEY, ID, timestamp, BODY)

    assert verify([KEY], headers(signature, timestamp=timestamp), BODY, NOW) == SignatureRefused()


def test_either_secret_of_a_rotation_is_accepted_and_a_third_is_not() -> None:
    old = sign(KEY, ID, TIMESTAMP, BODY)
    new = sign(OTHER_KEY, ID, TIMESTAMP, BODY)
    stranger = sign(b"nobody", ID, TIMESTAMP, BODY)

    assert isinstance(verify([KEY, OTHER_KEY], headers(old), BODY, NOW), VerifiedDelivery)
    assert isinstance(verify([KEY, OTHER_KEY], headers(new), BODY, NOW), VerifiedDelivery)
    assert verify([KEY, OTHER_KEY], headers(stranger), BODY, NOW) == SignatureRefused()


def test_one_valid_signature_among_several_offered_is_enough() -> None:
    offered = f"v1,AAAA {sign(KEY, ID, TIMESTAMP, BODY)} v2,BBBB"

    assert isinstance(verify([KEY], headers(offered), BODY, NOW), VerifiedDelivery)


@pytest.mark.parametrize("missing", ["id", "timestamp", "signature"])
def test_a_missing_header_is_refused(missing: str) -> None:
    present = headers(sign(KEY, ID, TIMESTAMP, BODY))
    del present[f"svix-{missing}"]

    assert verify([KEY], present, BODY, NOW) == SignatureRefused()


def test_no_key_accepts_nothing() -> None:
    assert verify([], headers(sign(KEY, ID, TIMESTAMP, BODY)), BODY, NOW) == SignatureRefused()


def test_a_signature_of_another_version_is_refused() -> None:
    signature = sign(KEY, ID, TIMESTAMP, BODY).replace("v1,", "v2,")

    assert verify([KEY], headers(signature), BODY, NOW) == SignatureRefused()


def test_the_secret_is_the_marker_then_base64() -> None:
    assert decode_webhook_secret(secret_of(KEY)) == KEY
    for wrong in ("", "whsec_", "whsec_not base64!", "plain", base64.b64encode(KEY).decode()):
        with pytest.raises(ValueError, match="webhook secret"):
            decode_webhook_secret(wrong)


def test_the_settings_refuse_a_secret_of_the_wrong_shape_without_echoing_it() -> None:
    with pytest.raises(ValidationError) as refused:
        Settings(
            environment=Environment.TEST, email_resend_webhook_secrets=SecretStr("not-a-secret")
        )

    assert "not-a-secret" not in str(refused.value)
    assert "APP_EMAIL_RESEND_WEBHOOK_SECRETS" in str(refused.value)


def test_the_settings_read_several_secrets_separated_by_commas() -> None:
    settings = Settings(
        environment=Environment.TEST,
        email_resend_webhook_secrets=SecretStr(f"{secret_of(KEY)}, {secret_of(OTHER_KEY)}"),
    )

    assert settings.email_resend_webhook_secret_keys() == (KEY, OTHER_KEY)
    assert Settings(environment=Environment.TEST).email_resend_webhook_secret_keys() == ()


def webhook_client(secrets: SecretStr | None) -> TestClient:
    settings = Settings(environment=Environment.TEST, email_resend_webhook_secrets=secrets)
    # No origin and no custom header: a provider is not a browser (ADR-0066 rule 1).
    return TestClient(create_app(settings))


def post(client: TestClient, body: bytes, signature_headers: dict[str, str]) -> int:
    response = client.post("/api/webhooks/resend", content=body, headers=signature_headers)
    return int(response.status_code)


def test_the_route_is_off_without_a_secret_and_for_an_unknown_provider() -> None:
    signed = headers(sign(KEY, ID, TIMESTAMP, BODY))

    assert post(webhook_client(None), BODY, signed) == 404
    on = webhook_client(SecretStr(secret_of(KEY)))
    for unknown in ("nobody", "n" * 200):
        assert on.post(f"/api/webhooks/{unknown}", content=BODY, headers=signed).status_code == 404


def test_a_bad_signature_is_a_401_without_a_reason() -> None:
    client = webhook_client(SecretStr(secret_of(KEY)))
    now = str(int(utc_now().timestamp()))

    response = client.post(
        "/api/webhooks/resend", content=BODY, headers=headers("v1,AAAA", timestamp=now)
    )

    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"
    assert response.json()["errors"] == []


def test_a_signed_event_of_a_type_not_processed_is_answered_200_and_stored_nowhere() -> None:
    client = webhook_client(SecretStr(secret_of(KEY)))
    body = json.dumps({"type": "contact.created"}).encode()
    now = str(int(utc_now().timestamp()))

    # No database: the client does not run the start-up, so a write would fail the request.
    assert post(client, body, headers(sign(KEY, ID, now, body), timestamp=now)) == 200


def test_a_body_over_the_limit_is_refused_before_its_signature_is_read() -> None:
    client = webhook_client(SecretStr(secret_of(KEY)))

    response = client.post("/api/webhooks/resend", content=b"x" * (256 * 1024 + 1))

    assert response.status_code == 413


def test_the_published_vector_of_the_scheme_gives_its_signature() -> None:
    # The example of the Svix documentation, which Resend's events follow: not signed by this module.
    key = decode_webhook_secret("whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw")

    signature = sign(key, "msg_p5jXN8AQM9LWM0D4loKWxJek", "1614265330", b'{"test": 2432232314}')

    assert signature == "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="


def test_a_flood_of_offered_signatures_costs_one_hash_per_key_or_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.core.webhook_signature as module

    calls: list[int] = []
    real = module.sign

    def counting(*arguments: object) -> str:
        calls.append(1)
        return real(*arguments)  # type: ignore[arg-type]

    monkeypatch.setattr(module, "sign", counting)
    flood = " ".join(["v1,AAAA"] * 400)

    # Within the header's size: the 10 first are read, the body is hashed once per key.
    assert verify([KEY, OTHER_KEY], headers(flood[:2000]), BODY, NOW) == SignatureRefused()
    assert len(calls) == 2
    # Over the size: refused before any hashing.
    calls.clear()
    assert verify([KEY], headers(flood), BODY, NOW) == SignatureRefused()
    assert calls == []


def test_a_valid_signature_after_the_tenth_offered_is_not_read() -> None:
    valid = sign(KEY, ID, TIMESTAMP, BODY)
    offered = " ".join(["v1,AAAA"] * 10 + [valid])

    assert verify([KEY], headers(offered), BODY, NOW) == SignatureRefused()


def test_a_body_streamed_without_a_length_is_cut_at_the_limit() -> None:
    client = webhook_client(SecretStr(secret_of(KEY)))

    def chunks() -> Iterator[bytes]:
        for _ in range(5):
            yield b"x" * (64 * 1024)

    response = client.post("/api/webhooks/resend", content=chunks())

    assert response.status_code == 413
