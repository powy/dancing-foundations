"""The warning that an inactive account will be deleted: its text and its place in the outbox (C08).

The texts are the shared catalogs' and the link is described in `contract/emails/inactivity-warning.md`.
The date is written `YYYY-MM-DD` in UTC, so it reads the same in every language.
"""

import datetime as dt
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email_catalogs import load_catalog
from app.platform.accounts.auth_emails import FOOTER, EmailContext, sign_in_link
from app.platform.email.api import EmailToSend, Layout, layout_message, queue_email


@dataclass(frozen=True)
class InactivityWarningEmail:
    """One warning to send: to whom, in which language, and the day the account will be deleted."""

    recipient: str
    language: str
    deletion_date: dt.date

    def __repr__(self) -> str:
        return (
            f"InactivityWarningEmail(recipient=<redacted>, language={self.language!r}, "
            f"deletion_date={self.deletion_date!r})"
        )


def render_inactivity_warning(email: InactivityWarningEmail, context: EmailContext) -> EmailToSend:
    """The message for `email`, in its language; an untranslated text is the English source."""
    catalog = load_catalog(email.language)
    return layout_message(
        email.recipient,
        Layout(
            subject=catalog.text(
                "Your account at %(application)s will be deleted if you do not sign in",
                application=context.application,
            ),
            before_link=catalog.text(
                "You have not used your account for a long time. It will be deleted on "
                "%(date)s, with the data tied to it, unless you sign in before then. "
                "To keep it, open this link and sign in:",
                date=email.deletion_date.isoformat(),
            ),
            link=sign_in_link(context.public_url),
            after_link=(
                catalog.text("Signing in before that date cancels the deletion."),
                catalog.text("If you no longer need your account, you do not have to do anything."),
            ),
            footer=catalog.text(FOOTER, application=context.application),
        ),
    )


async def queue_inactivity_warning(
    session: AsyncSession, email: InactivityWarningEmail, context: EmailContext
) -> None:
    """Write the email and its job on the caller's session: it leaves after the commit only."""
    await queue_email(session, render_inactivity_warning(email, context))
