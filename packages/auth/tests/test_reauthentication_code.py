"""The re-authentication code of `contract/stored-formats.md`: its digits and its stored hash."""

import uuid

import pytest
from foundation_auth.tokens import encode_code, hash_code

SESSION = uuid.UUID("019b4f3e-0000-7000-8000-000000000001")
ROW = uuid.UUID("019b4f3e-0000-7000-8000-000000000002")


@pytest.mark.req("CASE-AUTH-053")
@pytest.mark.parametrize(
    ("number", "code"), [(0, "00000000"), (1234, "00001234"), (10**8 - 1, "99999999")]
)
def test_a_code_is_eight_digits_with_its_leading_zeros(number: int, code: str) -> None:
    assert encode_code(number) == code


@pytest.mark.req("CASE-AUTH-053")
def test_the_hash_is_that_of_the_session_the_row_and_the_digits() -> None:
    # Computed apart: the SHA-256 of the 16 bytes of each identifier, then of `00001234`.
    assert hash_code(SESSION, ROW, "00001234").hex() == (
        "54c55694baaac1289048ed9106febb1cd15ed31ca16eb263481bc81d4c924d81"
    )


@pytest.mark.req("CASE-AUTH-054")
def test_another_session_another_row_or_another_code_has_another_hash() -> None:
    hashes = {
        hash_code(SESSION, ROW, "00001234"),
        hash_code(ROW, SESSION, "00001234"),
        hash_code(SESSION, SESSION, "00001234"),
        hash_code(SESSION, ROW, "00001235"),
    }

    assert len(hashes) == 4
