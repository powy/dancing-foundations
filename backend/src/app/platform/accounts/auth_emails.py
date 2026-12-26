"""The emails of sign-up: their text, from the shared catalogs, and their place in the outbox.

The authentication package decides which email goes to whom (`SignUpLinkEmail`,
`AccountExistsEmail`); the application writes it (ADR-0072): `render` makes the message in the
language of the email, with the layout of this backend, and `OutboxEmails` queues it in the
transaction of the request, so it leaves after the commit and never when the request fails.
The texts and the links are described in `contract/emails/`.
"""

import math
from dataclasses import dataclass
from typing import assert_never

from foundation_auth.account_deletion import AccountDeletedEmail
from foundation_auth.email_change import (
    EmailChangedEmail,
    EmailChangeEmail,
    EmailChangeLinkEmail,
    EmailChangeRequestedEmail,
)
from foundation_auth.password_reset import (
    PasswordChangedEmail,
    PasswordResetLinkEmail,
    ResetEmail,
)
from foundation_auth.reauthentication_code import ReauthenticationCodeEmail
from foundation_auth.sign_up import (
    AccountExistsEmail,
    AuthEmail,
    ProviderSignUpLinkEmail,
    SignUpLinkEmail,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email_catalogs import load_catalog
from app.platform.email.api import EmailToSend, Layout, layout_message, queue_email

FOOTER = "You received this email because of your account at %(application)s."
SECONDS_PER_HOUR = 3600
SECONDS_PER_MINUTE = 60


@dataclass(frozen=True)
class EmailContext:
    """What the emails are made with: where the links point, who the application is, and how long
    the link, or the code, can be used."""

    public_url: str
    application: str
    link_lifetime_seconds: int


def sign_up_link(public_url: str, token: str) -> str:
    # The token is in the fragment, which a browser never sends to a server or a proxy (ADR-0050).
    return f"{public_url}/signup/complete#token={token}"


def provider_sign_up_link(public_url: str, token: str) -> str:
    # In the fragment too (ADR-0050); the page asks for the terms before it consumes the link.
    return f"{public_url}/signup/provider#token={token}"


def password_reset_link(public_url: str, token: str) -> str:
    # In the fragment too (ADR-0050); the page asks for a new password before it consumes the link.
    return f"{public_url}/reset-password#token={token}"


def email_change_link(public_url: str, token: str) -> str:
    # In the fragment too (ADR-0050); the page asks for a click before it consumes the link.
    return f"{public_url}/confirm-email#token={token}"


def sign_in_link(public_url: str) -> str:
    return f"{public_url}/sign-in"


def sign_up_page_link(public_url: str) -> str:
    return f"{public_url}/signup"


_message = layout_message


LinkOrNoticeEmail = AuthEmail | ResetEmail | EmailChangeEmail | AccountDeletedEmail
AccountEmail = LinkOrNoticeEmail | ReauthenticationCodeEmail


def render(email: AccountEmail, context: EmailContext) -> EmailToSend:
    """The message for `email`, in its language; an untranslated text is the English source."""
    # Apart from the others: with one more case their `match` passes Ruff's complexity limit.
    if isinstance(email, ReauthenticationCodeEmail):
        return _render_code(email, context)
    return _render_link_or_notice(email, context)


def _render_code(email: ReauthenticationCodeEmail, context: EmailContext) -> EmailToSend:
    catalog = load_catalog(email.language)
    minutes = max(1, math.ceil(context.link_lifetime_seconds / SECONDS_PER_MINUTE))
    layout = Layout(
        # The code is not in the subject, which a locked screen may show.
        catalog.text("Your confirmation code for %(application)s", application=context.application),
        catalog.text(
            "Enter this code on the page that asked for it, to confirm that it is you: %(code)s",
            code=email.code,
        )
        + "\n\n"
        + catalog.text(
            "If you did not ask for this code, someone may be using your account. "
            "Open this link, sign in and sign out everywhere:"
        ),
        sign_in_link(context.public_url),
        (
            catalog.text(
                "The code can be used once and expires in %(minutes)d minutes. "
                "Never give it to anyone.",
                minutes=minutes,
            ),
        ),
        catalog.text(FOOTER, application=context.application),
    )
    return _message(email.recipient, layout)


def _render_link_or_notice(email: LinkOrNoticeEmail, context: EmailContext) -> EmailToSend:
    catalog = load_catalog(email.language)
    footer = catalog.text(FOOTER, application=context.application)
    match email:
        case SignUpLinkEmail():
            hours = max(1, math.ceil(context.link_lifetime_seconds / SECONDS_PER_HOUR))
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "Confirm your email address for %(application)s",
                        application=context.application,
                    ),
                    catalog.text(
                        "Open this link to choose a password and finish creating your account:"
                    ),
                    sign_up_link(context.public_url, email.token),
                    (
                        catalog.text(
                            "The link can be used once and expires in %(hours)d hours.", hours=hours
                        ),
                        catalog.text(
                            "If you did not ask for this, ignore this email: no account is created "
                            "without the link."
                        ),
                    ),
                    footer,
                ),
            )
        case ProviderSignUpLinkEmail():
            hours = max(1, math.ceil(context.link_lifetime_seconds / SECONDS_PER_HOUR))
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "Confirm your email address for %(application)s",
                        application=context.application,
                    ),
                    catalog.text(
                        "Open this link to finish creating your account with your sign-in provider:"
                    ),
                    provider_sign_up_link(context.public_url, email.token),
                    (
                        catalog.text(
                            "The link can be used once and expires in %(hours)d hours.", hours=hours
                        ),
                        catalog.text(
                            "If you did not ask for this, ignore this email: no account is created "
                            "without the link."
                        ),
                    ),
                    footer,
                ),
            )
        case AccountExistsEmail():
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "You already have an account at %(application)s",
                        application=context.application,
                    ),
                    catalog.text(
                        "Someone asked to create an account with this email address, "
                        "but an account already exists."
                    )
                    + "\n\n"
                    + catalog.text("To sign in, open this link:"),
                    sign_in_link(context.public_url),
                    (
                        catalog.text(
                            "If you forgot your password, you can reset it from the sign-in page."
                        ),
                        catalog.text("If this was not you, you can ignore this email."),
                    ),
                    footer,
                ),
            )
        case PasswordResetLinkEmail():
            minutes = max(1, math.ceil(context.link_lifetime_seconds / SECONDS_PER_MINUTE))
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "Reset your password for %(application)s",
                        application=context.application,
                    ),
                    catalog.text(
                        "Someone asked to reset the password of your account. "
                        "Open this link to choose a new one:"
                    ),
                    password_reset_link(context.public_url, email.token),
                    (
                        catalog.text(
                            "The link can be used once and expires in %(minutes)d minutes.",
                            minutes=minutes,
                        ),
                        catalog.text(
                            "If you did not ask for this, ignore this email: "
                            "your password does not change without the link."
                        ),
                    ),
                    footer,
                ),
            )
        case PasswordChangedEmail():
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "Your password for %(application)s changed",
                        application=context.application,
                    ),
                    catalog.text(
                        "The password of your account was changed, "
                        "and you were signed out everywhere."
                    )
                    + "\n\n"
                    + catalog.text("To sign in with the new password, open this link:"),
                    sign_in_link(context.public_url),
                    (
                        catalog.text(
                            "If this was not you, reset your password again from the sign-in "
                            "page and contact us."
                        ),
                    ),
                    footer,
                ),
            )
        case EmailChangeLinkEmail():
            minutes = max(1, math.ceil(context.link_lifetime_seconds / SECONDS_PER_MINUTE))
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "Confirm your new email address for %(application)s",
                        application=context.application,
                    ),
                    catalog.text(
                        "Someone asked to change the email address of an account to this one. "
                        "Open this link to confirm the change:"
                    ),
                    email_change_link(context.public_url, email.token),
                    (
                        catalog.text(
                            "The link can be used once and expires in %(minutes)d minutes.",
                            minutes=minutes,
                        ),
                        catalog.text(
                            "If you did not ask for this, ignore this email: "
                            "the address of the account does not change without the link."
                        ),
                    ),
                    footer,
                ),
            )
        case EmailChangeRequestedEmail():
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "A change of email address was asked for your account at %(application)s",
                        application=context.application,
                    ),
                    catalog.text(
                        "Someone asked to change the email address of your account. "
                        "It changes only when the new address is confirmed."
                    )
                    + "\n\n"
                    + catalog.text("To sign in and check your account, open this link:"),
                    sign_in_link(context.public_url),
                    (
                        catalog.text(
                            "If this was not you, reset your password from the sign-in page "
                            "and contact us."
                        ),
                    ),
                    footer,
                ),
            )
        case EmailChangedEmail():
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "The email address of your account at %(application)s changed",
                        application=context.application,
                    ),
                    catalog.text(
                        "The email address of your account was changed. "
                        "You now sign in with the new address."
                    )
                    + "\n\n"
                    + catalog.text("To sign in with the new address, open this link:"),
                    sign_in_link(context.public_url),
                    (
                        catalog.text(
                            "If this was not you, reset your password from the sign-in page "
                            "and contact us."
                        ),
                    ),
                    footer,
                ),
            )
        case AccountDeletedEmail():
            return _message(
                email.recipient,
                Layout(
                    catalog.text(
                        "Your account at %(application)s was deleted",
                        application=context.application,
                    ),
                    catalog.text(
                        "Your account was deleted, and the data tied to it with it. "
                        "You can no longer sign in with it."
                    )
                    + "\n\n"
                    + catalog.text("To create a new account, open this link:"),
                    sign_up_page_link(context.public_url),
                    (catalog.text("If you did not ask for this, contact us now."),),
                    footer,
                ),
            )
        case _:
            assert_never(email)


class OutboxEmails:
    """The package's email port: render, then write the email and its job on the session."""

    def __init__(self, context: EmailContext) -> None:
        self._context = context

    async def queue(self, session: AsyncSession, email: AccountEmail) -> None:
        await queue_email(session, render(email, self._context))
