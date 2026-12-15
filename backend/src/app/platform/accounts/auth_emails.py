"""The emails of sign-up: their text, from the shared catalogs, and their place in the outbox.

The authentication package decides which email goes to whom (`SignUpLinkEmail`,
`AccountExistsEmail`); the application writes it (ADR-0072): `render` makes the message in the
language of the email, with the layout of this backend, and `OutboxEmails` queues it in the
transaction of the request, so it leaves after the commit and never when the request fails.
The texts and the links are described in `contract/emails/`.
"""

import math
from dataclasses import dataclass
from html import escape
from typing import assert_never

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
from foundation_auth.sign_up import AccountExistsEmail, AuthEmail, SignUpLinkEmail
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email_catalogs import load_catalog
from app.platform.email.api import EmailToSend, queue_email

FOOTER = "You received this email because of your account at %(application)s."
SECONDS_PER_HOUR = 3600
SECONDS_PER_MINUTE = 60


@dataclass(frozen=True)
class EmailContext:
    """What the emails are made with: where the links point, who the application is."""

    public_url: str
    application: str
    link_lifetime_seconds: int


def sign_up_link(public_url: str, token: str) -> str:
    # The token is in the fragment, which a browser never sends to a server or a proxy (ADR-0050).
    return f"{public_url}/signup/complete#token={token}"


def password_reset_link(public_url: str, token: str) -> str:
    # In the fragment too (ADR-0050); the page asks for a new password before it consumes the link.
    return f"{public_url}/reset-password#token={token}"


def email_change_link(public_url: str, token: str) -> str:
    # In the fragment too (ADR-0050); the page asks for a click before it consumes the link.
    return f"{public_url}/confirm-email#token={token}"


def sign_in_link(public_url: str) -> str:
    return f"{public_url}/sign-in"


@dataclass(frozen=True)
class Layout:
    """The parts of one email: a subject, a line, a link, closing lines and the footer."""

    subject: str
    before_link: str
    link: str
    after_link: tuple[str, ...]
    footer: str


def _message(recipient: str, layout: Layout) -> EmailToSend:
    text = "\n\n".join(
        [layout.before_link, layout.link, *layout.after_link, f"-- \n{layout.footer}"]
    )
    html = "".join(
        [
            f"<p>{escape(layout.before_link)}</p>",
            f'<p><a href="{escape(layout.link, quote=True)}">{escape(layout.link)}</a></p>',
            *(f"<p>{escape(line)}</p>" for line in layout.after_link),
            f"<p><small>{escape(layout.footer)}</small></p>",
        ]
    )
    return EmailToSend(recipient=recipient, subject=layout.subject, text=text, html=html)


def render(email: AuthEmail | ResetEmail | EmailChangeEmail, context: EmailContext) -> EmailToSend:
    """The message for `email`, in its language; an untranslated text is the English source."""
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
        case _:
            assert_never(email)


class OutboxEmails:
    """The package's email port: render, then write the email and its job on the session."""

    def __init__(self, context: EmailContext) -> None:
        self._context = context

    async def queue(
        self, session: AsyncSession, email: AuthEmail | ResetEmail | EmailChangeEmail
    ) -> None:
        await queue_email(session, render(email, self._context))
