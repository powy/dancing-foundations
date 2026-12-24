"""The email that invites an operator: its text, from the shared catalogs, and its link (ADR-0116).

It carries the link and never the enrollment code, which the person who invites hands over another
way: a mailbox read by someone else enrolls nothing (BKO-R7). The texts are described in
`contract/emails/operator-invitation.md`.
"""

import datetime as dt
import math
from dataclasses import dataclass, field

from app.core.email_catalogs import load_catalog
from app.platform.email.api import EmailToSend, Layout, layout_message


@dataclass(frozen=True)
class OperatorInvitationEmailContext:
    """Where the link points and what the application is called."""

    backoffice_url: str
    application: str


@dataclass(frozen=True)
class OperatorInvitationEmail:
    """One invitation to send: to whom, in which language, with which link."""

    recipient: str
    language: str
    token: str = field(repr=False)
    lifetime: dt.timedelta


def render_operator_invitation(
    email: OperatorInvitationEmail, context: OperatorInvitationEmailContext
) -> EmailToSend:
    """The message for `email`, in its language; an untranslated text is the English source."""
    catalog = load_catalog(email.language)
    application = context.application
    hours = math.ceil(email.lifetime / dt.timedelta(hours=1))
    return layout_message(
        email.recipient,
        Layout(
            subject=catalog.text(
                "You are invited to the backoffice of %(application)s", application=application
            ),
            before_link=catalog.text(
                "You were invited to be an operator of %(application)s. Open this link to choose "
                "your password and set up your second factor:",
                application=application,
            ),
            # The token is in the fragment, which a browser never sends to a server (ADR-0050).
            link=f"{context.backoffice_url}/invite#token={email.token}",
            after_link=(
                catalog.text(
                    "The link can be used once and expires in %(hours)d hours.", hours=hours
                ),
                catalog.text(
                    "The page also asks for an enrollment code. The person who invited you gives "
                    "it to you another way: it is never sent by email."
                ),
                catalog.text("Your access to the backoffice is recorded."),
                catalog.text("If you did not expect this invitation, ignore this email."),
            ),
            footer=catalog.text(
                "You received this email because someone invited this address to the backoffice "
                "of %(application)s.",
                application=application,
            ),
        ),
    )
