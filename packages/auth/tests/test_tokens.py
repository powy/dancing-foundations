"""Session and single-use tokens (stored-formats.md, CTR-R15): form, encoding and stored hash."""

import base64
import hashlib
import json
from pathlib import Path

import pytest
from foundation_auth.tokens import (
    HASH_BYTES,
    TOKEN_LENGTH,
    decode_token,
    hash_token,
    issue_token,
)

VECTORS = Path(__file__).parents[3] / "contract" / "auth-vectors.json"


@pytest.mark.req("CASE-SESSION-001")
def test_a_token_is_43_url_safe_characters_and_its_hash_is_the_sha256_of_its_32_bytes() -> None:
    issued = issue_token()

    assert len(issued.value) == TOKEN_LENGTH
    assert "=" not in issued.value
    raw = base64.urlsafe_b64decode(issued.value + "=")
    assert len(raw) == 32
    assert issued.token_hash == hashlib.sha256(raw).digest()
    assert len(issued.token_hash) == HASH_BYTES


@pytest.mark.req("CASE-SESSION-001")
def test_two_tokens_differ() -> None:
    assert issue_token().value != issue_token().value


@pytest.mark.req("CASE-SESSION-001")
def test_the_hash_of_the_value_a_client_sends_is_the_stored_hash() -> None:
    issued = issue_token()

    assert hash_token(issued.value) == issued.token_hash


@pytest.mark.req("CASE-SESSION-001")
@pytest.mark.parametrize(
    "value",
    [
        "",
        "short",
        "A" * 42,
        "A" * 44,
        "A" * 42 + "=",
        "A" * 42 + "+",
        "A" * 42 + "/",
        # 43 characters whose last one carries bits the 32 bytes do not: another spelling.
        "A" * 42 + "B",
        "é" * 43,
        " " + "A" * 42,
    ],
)
def test_a_value_that_is_not_the_canonical_form_of_a_token_is_none(value: str) -> None:
    assert decode_token(value) is None
    assert hash_token(value) is None


@pytest.mark.req("CASE-SESSION-001")
def test_a_token_is_never_in_its_representation() -> None:
    issued = issue_token()

    assert issued.value not in repr(issued)
    assert issued.token_hash.hex() not in repr(issued)


@pytest.mark.req("CTR-R15")
def test_the_vectors_of_the_contract_hash_to_their_stored_form() -> None:
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))["tokens"]

    assert vectors
    for vector in vectors:
        assert hash_token(vector["token"]) == bytes.fromhex(vector["sha256_hex"])
