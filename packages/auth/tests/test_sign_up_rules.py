"""The pure rules of sign-up: the stored form of an address and the policy of a new password."""

import json
from pathlib import Path

import pytest
from foundation_auth.emails import normalize_email
from foundation_auth.password_policy import (
    MAXIMUM_LENGTH,
    PasswordTooCommon,
    PasswordTooLong,
    PasswordTooShort,
    common_passwords,
    password_faults,
)

VECTORS = Path(__file__).parents[3] / "contract" / "auth-vectors.json"


@pytest.mark.req("CASE-AUTH-003")
@pytest.mark.parametrize(
    ("submitted", "stored"),
    [
        ("Ada@Example.ORG", "ada@example.org"),
        ("  ada@example.org ", "ada@example.org"),
        ("　ada@example.org ", "ada@example.org"),
        ("Ada.Lovelace+news@Example.org", "ada.lovelace+news@example.org"),
        ("ÉLISE@exemple.fr", "élise@exemple.fr"),
        ("ÉLISE@exemple.fr", "élise@exemple.fr"),
        # The full lowercase mapping: `İ` becomes `i` and a combining dot, in NFC.
        ("İ@example.org", "i̇@example.org"),
    ],
)
def test_an_address_is_stored_in_its_normalized_form(submitted: str, stored: str) -> None:
    assert normalize_email(submitted) == stored


@pytest.mark.req("CASE-AUTH-003")
@pytest.mark.parametrize(
    "submitted",
    [
        "ada@@example.org",
        "@example.org",
        "ada@",
        "ada.example.org",
        "",
        "   ",
        "a@b@c.org",
        # What a command line gives for bytes that are not UTF-8.
        "ad\udce9@example.org",
    ],
)
def test_what_is_not_an_address_is_refused(submitted: str) -> None:
    assert normalize_email(submitted) is None


@pytest.mark.req("CASE-AUTH-003")
def test_an_address_longer_than_254_bytes_is_refused_and_one_of_254_is_kept() -> None:
    domain = "@example.org"
    longest = "a" * (254 - len(domain)) + domain

    assert normalize_email(longest) == longest
    assert normalize_email("a" + longest) is None
    # The limit is in bytes, not characters.
    assert normalize_email("é" * 125 + domain) is None


@pytest.mark.req("CASE-AUTH-003")
def test_the_separators_of_unicode_that_python_strips_but_the_format_keeps_are_kept() -> None:
    # U+001F is no `White_Space`: it is part of the address, which the database then holds as is.
    assert normalize_email("\x1fada@example.org") == "\x1fada@example.org"


@pytest.mark.req("CASE-AUTH-004")
def test_a_password_needs_the_minimum_length_in_characters() -> None:
    assert password_faults("é" * 11, 12) == (PasswordTooShort(12),)
    assert password_faults("é" * 12, 12) == ()
    assert password_faults("a very long passphrase", 15) == ()


@pytest.mark.req("CASE-AUTH-004")
def test_a_common_password_is_refused_in_any_letter_case() -> None:
    assert PasswordTooCommon() in password_faults("PassWord1234", 8)
    assert password_faults("PassWord1234", 8) == (PasswordTooCommon(),)


@pytest.mark.req("CASE-AUTH-004")
def test_each_fault_is_listed_and_a_too_long_text_is_refused_before_anything_else() -> None:
    assert password_faults("password", 12) == (PasswordTooShort(12), PasswordTooCommon())
    assert password_faults("x" * (MAXIMUM_LENGTH + 1), 12) == (PasswordTooLong(MAXIMUM_LENGTH),)
    assert password_faults("x" * MAXIMUM_LENGTH, 12) == ()


@pytest.mark.req("CASE-AUTH-004")
def test_the_password_is_not_trimmed_or_normalized_by_the_policy() -> None:
    # Eleven letters and a space is twelve characters: the space counts.
    assert password_faults("elevenlette ", 12) == ()


@pytest.mark.req("CASE-AUTH-004")
def test_the_shipped_list_is_lower_case_and_not_empty() -> None:
    listed = common_passwords()

    assert len(listed) > 300
    assert all(entry == entry.lower() for entry in listed)
    assert "password123456" in listed


@pytest.mark.req("CTR-R15")
def test_every_address_vector_of_the_contract_is_normalized_as_written() -> None:
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))["addresses"]

    assert vectors
    for vector in vectors:
        assert normalize_email(vector["submitted"]) == vector["normalized"], vector["submitted"]
