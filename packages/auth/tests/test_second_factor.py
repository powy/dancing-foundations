"""The second factor (CASE-OPS-001 to CASE-OPS-003, ADR-0116): authenticator codes, their secrets, recovery codes."""

import datetime as dt
import json
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from foundation_auth.second_factor import (
    EncryptedTotpSecret,
    RecoveryCodeAccepted,
    RecoveryCodeRefused,
    TotpCodeAccepted,
    TotpCodeRefused,
    TotpEncryptionKey,
    TotpSecretUnreadableError,
    check_totp_code,
    current_totp_code,
    decrypt_totp_secret,
    encrypt_totp_secret,
    hash_enrollment_code,
    hash_recovery_code,
    issue_enrollment_code,
    issue_recovery_codes,
    issue_totp_secret,
    read_totp_secret,
    totp_uri,
    use_recovery_code,
    written_totp_secret,
)

VECTORS = json.loads(
    (Path(__file__).parents[3] / "contract" / "auth-vectors.json").read_text(encoding="utf-8")
)
# The secret of RFC 6238's test vectors; at 59 seconds, in step 1, its code is 287082.
RFC_SECRET = b"12345678901234567890"
RFC_CODE = "287082"
RFC_STEP = 1
KEY = TotpEncryptionKey(bytes(32))
OTHER_KEY = TotpEncryptionKey(bytes([1]) * 32)
FACTOR_ID = uuid.UUID("0192f0c1-2b3a-7c4d-8e5f-a0b1c2d3e4f5")
OTHER_FACTOR_ID = uuid.UUID("0192f0c1-2b3a-7c4d-8e5f-0123456789ab")


def test_a_secret_is_written_the_way_it_is_read() -> None:
    assert written_totp_secret(RFC_SECRET) == "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert read_totp_secret(written_totp_secret(RFC_SECRET)) == RFC_SECRET


def test_the_address_of_a_secret_names_the_application_and_the_person() -> None:
    address = urlsplit(totp_uri(RFC_SECRET, "Dancing & co", "lea@example.org"))

    assert (address.scheme, address.netloc) == ("otpauth", "totp")
    assert unquote(address.path) == "/Dancing & co:lea@example.org"
    # The digits and the period are the format's defaults, and are left out.
    assert parse_qs(address.query) == {
        "secret": ["GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"],
        "issuer": ["Dancing & co"],
    }


def at(unix_seconds: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(unix_seconds, dt.UTC)


@pytest.mark.req("CASE-OPS-001")
@pytest.mark.parametrize("vector", VECTORS["totp_codes"])
def test_the_vectors_of_the_contract_accept_and_refuse_authenticator_codes(
    vector: dict[str, Any],
) -> None:
    accepted_step = vector["accepted_step"]

    assert check_totp_code(
        bytes.fromhex(vector["secret_hex"]),
        vector["code"],
        at(vector["unix_seconds"]),
        vector["last_accepted_step"],
    ) == (TotpCodeRefused() if accepted_step is None else TotpCodeAccepted(accepted_step))


@pytest.mark.req("CASE-OPS-001")
@pytest.mark.parametrize(
    ("unix_seconds", "accepted"),
    # Step 1 lasts from 30 to 59 seconds: its code is good one step before and one step after.
    [(0, True), (89, True), (90, False)],
)
def test_a_code_is_refused_outside_its_window(unix_seconds: int, *, accepted: bool) -> None:
    expected = TotpCodeAccepted(RFC_STEP) if accepted else TotpCodeRefused()

    assert check_totp_code(RFC_SECRET, RFC_CODE, at(unix_seconds), None) == expected


@pytest.mark.req("CASE-OPS-001")
def test_a_code_is_accepted_once() -> None:
    first = check_totp_code(RFC_SECRET, RFC_CODE, at(59), None)
    assert isinstance(first, TotpCodeAccepted)

    assert check_totp_code(RFC_SECRET, RFC_CODE, at(59), first.step) == TotpCodeRefused()


@pytest.mark.req("CASE-OPS-001")
@pytest.mark.parametrize(
    "code",
    ["", "287083", "87082", "2870820", " 287082", "287082\n", "287 082", "28708२", "２８７０８２"],
)
def test_a_wrong_or_malformed_code_is_refused(code: str) -> None:
    assert check_totp_code(RFC_SECRET, code, at(59), None) == TotpCodeRefused()


@pytest.mark.req("CASE-OPS-001")
@pytest.mark.parametrize(
    ("unix_seconds", "code"),
    [(29, "755224"), (30, RFC_CODE), (59, RFC_CODE), (1111111109, "081804")],
)
def test_the_current_code_is_the_one_of_its_30_seconds(unix_seconds: int, code: str) -> None:
    now = at(unix_seconds)

    assert current_totp_code(RFC_SECRET, now) == code
    assert check_totp_code(RFC_SECRET, code, now, None) == TotpCodeAccepted(unix_seconds // 30)


@pytest.mark.req("CASE-OPS-006")
@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", RFC_SECRET),
        ("gezdgnbvgy3tqojqgezdgnbvgy3tqojq", None),
        ("GEZDGNBVGY3TQOJQ", None),
        ("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOI=", None),
        ("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJé", None),
        ("", None),
    ],
    ids=["20 bytes", "lowercase", "short", "padded", "not ASCII", "empty"],
)
def test_a_secret_is_read_from_the_base32_an_authenticator_application_takes(
    text: str, secret: bytes | None
) -> None:
    assert read_totp_secret(text) == secret


@pytest.mark.req("CASE-OPS-001")
def test_an_instant_without_an_offset_is_refused() -> None:
    with pytest.raises(TypeError):
        check_totp_code(RFC_SECRET, RFC_CODE, at(59).replace(tzinfo=None), None)
    with pytest.raises(TypeError):
        current_totp_code(RFC_SECRET, dt.datetime(2026, 12, 24, 12, 0))  # noqa: DTZ001 - the fault


@pytest.mark.req("CASE-OPS-002")
def test_a_new_secret_is_20_bytes_and_random() -> None:
    assert len(issue_totp_secret()) == 20
    assert issue_totp_secret() != issue_totp_secret()


@pytest.mark.req("CASE-OPS-002")
@pytest.mark.parametrize("vector", VECTORS["totp_secrets"])
def test_the_vectors_of_the_contract_decrypt_to_their_secret(vector: dict[str, str]) -> None:
    key = TotpEncryptionKey(bytes.fromhex(vector["key_hex"]))
    stored = EncryptedTotpSecret(vector["key_id"], bytes.fromhex(vector["encrypted_hex"]))

    assert key.key_id == vector["key_id"]
    assert decrypt_totp_secret([key], uuid.UUID(vector["factor_id"]), stored) == bytes.fromhex(
        vector["secret_hex"]
    )


@pytest.mark.req("CASE-OPS-002")
def test_an_encrypted_secret_is_read_again_with_the_key_it_names() -> None:
    stored = encrypt_totp_secret(KEY, FACTOR_ID, RFC_SECRET)

    assert stored.key_id == KEY.key_id
    assert len(stored.encrypted_secret) == 48
    assert RFC_SECRET not in stored.encrypted_secret
    assert decrypt_totp_secret([OTHER_KEY, KEY], FACTOR_ID, stored) == RFC_SECRET


@pytest.mark.req("CASE-OPS-002")
def test_two_encryptions_of_one_secret_differ() -> None:
    first = encrypt_totp_secret(KEY, FACTOR_ID, RFC_SECRET)

    assert encrypt_totp_secret(KEY, FACTOR_ID, RFC_SECRET) != first


@pytest.mark.req("CASE-OPS-002")
def test_a_secret_is_unreadable_without_its_key_for_another_factor_or_once_changed() -> None:
    stored = encrypt_totp_secret(KEY, FACTOR_ID, RFC_SECRET)
    changed = bytes([stored.encrypted_secret[0] ^ 1]) + stored.encrypted_secret[1:]

    with pytest.raises(TotpSecretUnreadableError):
        decrypt_totp_secret([OTHER_KEY], FACTOR_ID, stored)
    with pytest.raises(TotpSecretUnreadableError):
        decrypt_totp_secret([KEY], OTHER_FACTOR_ID, stored)
    with pytest.raises(TotpSecretUnreadableError):
        misnamed = EncryptedTotpSecret(OTHER_KEY.key_id, stored.encrypted_secret)
        decrypt_totp_secret([KEY], FACTOR_ID, misnamed)
    for damaged in (changed, stored.encrypted_secret[:-1], b""):
        with pytest.raises(TotpSecretUnreadableError):
            decrypt_totp_secret([KEY], FACTOR_ID, EncryptedTotpSecret(KEY.key_id, damaged))


@pytest.mark.req("CASE-OPS-002")
@pytest.mark.parametrize("length", [0, 19, 21])
def test_a_secret_that_is_not_20_bytes_is_not_encrypted(length: int) -> None:
    with pytest.raises(ValueError, match="20 bytes"):
        encrypt_totp_secret(KEY, FACTOR_ID, bytes(length))


@pytest.mark.req("CASE-OPS-002")
def test_a_stored_secret_of_another_length_is_unreadable_even_when_authentic() -> None:
    nonce = bytes(12)
    associated_data = f"totp-secret:{FACTOR_ID}".encode()
    authentic = nonce + AESGCM(KEY.value).encrypt(nonce, bytes(19), associated_data)

    with pytest.raises(TotpSecretUnreadableError):
        decrypt_totp_secret([KEY], FACTOR_ID, EncryptedTotpSecret(KEY.key_id, authentic))


@pytest.mark.req("CASE-OPS-002")
@pytest.mark.parametrize("length", [0, 16, 31, 33])
def test_a_key_that_is_not_32_bytes_is_refused(length: int) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        TotpEncryptionKey(bytes(length))


@pytest.mark.req("CASE-OPS-002")
def test_a_key_is_never_in_its_representation() -> None:
    assert repr(KEY.value) not in repr(KEY)


@pytest.mark.req("CASE-OPS-003")
def test_ten_different_recovery_codes_are_issued_in_the_form_people_read() -> None:
    codes = issue_recovery_codes()

    assert len({code.value for code in codes}) == 10
    for code in codes:
        assert re.fullmatch(r"[A-Z2-7]{4}(-[A-Z2-7]{4}){5}", code.value)
        assert hash_recovery_code(code.value) == code.code_hash
        assert code.value not in repr(code)


@pytest.mark.req("CASE-OPS-005")
def test_an_enrollment_code_has_the_form_and_the_hash_of_a_recovery_code() -> None:
    codes = [issue_enrollment_code() for _ in range(20)]

    assert len({code.value for code in codes}) == 20
    for code in codes:
        assert re.fullmatch(r"[A-Z2-7]{4}(-[A-Z2-7]{4}){5}", code.value)
        assert hash_enrollment_code(code.value.lower()) == code.code_hash
        assert hash_enrollment_code(code.value) == hash_recovery_code(code.value)
        assert code.value not in repr(code)
    assert hash_enrollment_code("not a code") is None


@pytest.mark.req("CASE-OPS-003")
@pytest.mark.parametrize("vector", VECTORS["recovery_codes"])
def test_the_vectors_of_the_contract_hash_recovery_codes(vector: dict[str, str | None]) -> None:
    submitted, sha256_hex = vector["submitted"], vector["sha256_hex"]
    assert submitted is not None

    assert hash_recovery_code(submitted) == (
        None if sha256_hex is None else bytes.fromhex(sha256_hex)
    )


@pytest.mark.req("CASE-OPS-003")
def test_a_recovery_code_is_accepted_once_and_leaves_the_others_usable() -> None:
    codes = issue_recovery_codes()

    first_use = use_recovery_code([code.code_hash for code in codes], codes[3].value)

    assert isinstance(first_use, RecoveryCodeAccepted)
    assert len(first_use.remaining_hashes) == 9
    assert use_recovery_code(first_use.remaining_hashes, codes[3].value) == RecoveryCodeRefused()
    assert isinstance(
        use_recovery_code(first_use.remaining_hashes, codes[4].value), RecoveryCodeAccepted
    )


@pytest.mark.req("CASE-OPS-003")
def test_an_unknown_or_malformed_recovery_code_is_refused() -> None:
    hashes = [code.code_hash for code in issue_recovery_codes()]

    assert use_recovery_code(hashes, "AAAA-AAAA-AAAA-AAAA-AAAA-AAAA") == RecoveryCodeRefused()
    assert use_recovery_code(hashes, "not a code") == RecoveryCodeRefused()
