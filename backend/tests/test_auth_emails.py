"""The sign-up emails: their text from the shared catalogs, their links, their layout."""

import datetime as dt
from pathlib import Path

import pytest
from foundation_auth.password_reset import PasswordChangedEmail, PasswordResetLinkEmail
from foundation_auth.reauthentication_code import ReauthenticationCodeEmail
from foundation_auth.sign_up import AccountExistsEmail, SignUpLinkEmail

from app.core.email_catalogs import CATALOG_DIRECTORY, load_catalog, parse_catalog
from app.platform.accounts.auth_emails import EmailContext, render

TOKEN = "T" * 43
CONTEXT = EmailContext(
    public_url="https://app.example.org", application="Dancing", link_lifetime_seconds=24 * 3600
)
EXPIRES = dt.datetime(2026, 12, 16, tzinfo=dt.UTC)


def link_email(language: str = "en") -> SignUpLinkEmail:
    return SignUpLinkEmail(
        recipient="ada@example.org", language=language, token=TOKEN, expires_at=EXPIRES
    )


def test_the_link_email_carries_the_token_in_the_fragment_and_names_the_application() -> None:
    message = render(link_email(), CONTEXT)

    assert message.recipient == "ada@example.org"
    assert message.subject == "Confirm your email address for Dancing"
    assert f"https://app.example.org/signup/complete#token={TOKEN}" in message.text
    assert "expires in 24 hours" in message.text
    assert message.text.endswith("You received this email because of your account at Dancing.")
    assert message.html is not None
    assert f'href="https://app.example.org/signup/complete#token={TOKEN}"' in message.html


def test_the_notice_for_an_address_with_an_account_offers_to_sign_in_and_holds_no_token() -> None:
    message = render(AccountExistsEmail(recipient="ada@example.org", language="en"), CONTEXT)

    assert message.subject == "You already have an account at Dancing"
    assert "Someone asked to create an account with this email address" in message.text
    assert "https://app.example.org/sign-in" in message.text
    assert "token" not in message.text


def test_an_email_is_in_the_language_asked_and_falls_back_to_english() -> None:
    french = render(link_email("fr"), CONTEXT)
    fallback = render(link_email("de"), CONTEXT)
    regional = render(link_email("fr-CA"), CONTEXT)

    assert french.subject == "Confirmez votre adresse e-mail pour Dancing"
    assert regional.subject == french.subject
    assert fallback.subject == "Confirm your email address for Dancing"


def test_a_short_lifetime_is_told_as_one_hour_not_zero() -> None:
    message = render(link_email(), EmailContext("https://app.example.org", "Dancing", 600))

    assert "expires in 1 hours" in message.text


def test_the_name_of_the_application_is_escaped_in_the_html_version() -> None:
    message = render(
        link_email(), EmailContext("https://app.example.org", "<b>Dancing</b> & Co", 3600)
    )

    assert message.html is not None
    assert "<b>Dancing</b>" not in message.html
    assert "&lt;b&gt;Dancing&lt;/b&gt; &amp; Co" in message.html


def test_a_language_that_is_not_a_folder_name_reads_no_file(tmp_path: Path) -> None:
    assert load_catalog("../../etc", tmp_path).translations == {}
    assert load_catalog("xx", tmp_path).translations == {}


def test_a_catalog_is_read_by_source_text_with_continued_lines_and_escapes() -> None:
    catalog = parse_catalog(
        'msgid ""\nmsgstr "Language: fr\\n"\n\n'
        '#. a comment\nmsgid "Hello \\"you\\""\nmsgstr "Bonjour "\n"\\"toi\\""\n\n'
        'msgid "Untranslated"\nmsgstr ""\n'
    )

    assert catalog == {'Hello "you"': 'Bonjour "toi"', "Untranslated": ""}


def test_every_text_of_the_template_is_translated_in_the_shipped_french_catalog() -> None:
    template = parse_catalog((CATALOG_DIRECTORY / "messages.pot").read_text("utf-8"))
    french = load_catalog("fr").translations

    assert set(template) == set(french)
    assert all(french.values())


def test_the_reset_email_has_its_link_in_the_fragment_and_a_lifetime_in_minutes() -> None:
    email = PasswordResetLinkEmail(
        recipient="ada@example.org", language="en", token=TOKEN, expires_at=EXPIRES
    )

    message = render(email, EmailContext("https://app.example.org", "Dancing", 1800))

    assert message.subject == "Reset your password for Dancing"
    assert f"https://app.example.org/reset-password#token={TOKEN}" in message.text
    assert "expires in 30 minutes" in message.text
    assert TOKEN not in repr(email)


def test_the_notice_that_a_password_changed_is_translated_and_holds_no_token() -> None:
    message = render(PasswordChangedEmail(recipient="ada@example.org", language="fr"), CONTEXT)

    assert message.subject == "Votre mot de passe pour Dancing a changé"
    assert "https://app.example.org/sign-in" in message.text
    assert "token" not in message.text


@pytest.mark.req("CASE-AUTH-053")
def test_the_code_email_holds_its_code_in_the_text_only_and_a_link_with_no_token() -> None:
    email = ReauthenticationCodeEmail(recipient="ada@example.org", language="en", code="00123456")

    message = render(email, EmailContext("https://app.example.org", "Dancing", 600))

    assert message.recipient == "ada@example.org"
    assert message.subject == "Your confirmation code for Dancing"
    assert "to confirm that it is you: 00123456" in message.text
    assert "expires in 10 minutes" in message.text
    assert "https://app.example.org/sign-in\n" in message.text
    assert "token" not in message.text
    # Neither the code nor the address reaches a log through the email's representation.
    assert "00123456" not in repr(email)
    assert "ada@example.org" not in repr(email)
