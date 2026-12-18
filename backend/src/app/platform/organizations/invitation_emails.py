"""The invitation email: its text, from the shared catalogs, and its place in the outbox (C11).

The organization's name is in the body, never in the subject, since a subject is one line and a
name is what a person typed. The link and the texts are described in `contract/emails/invitation.md`.
"""

import math
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email_catalogs import load_catalog
from app.platform.email.api import EmailToSend, Layout, layout_message, queue_email

SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class InvitationEmailContext:
    """What the email is made with: where the link points, who the application is, how long it holds."""

    public_url: str
    application: str
    lifetime_seconds: int


@dataclass(frozen=True)
class InvitationEmail:
    """One invitation to send: to whom, in which language, for which organization."""

    recipient: str
    language: str
    organization_name: str
    token: str


def invitation_link(public_url: str, token: str) -> str:
    # The token is in the fragment, which a browser never sends to a server or a proxy (ADR-0050).
    return f"{public_url}/invite#token={token}"


def render_invitation(email: InvitationEmail, context: InvitationEmailContext) -> EmailToSend:
    """The message for `email`, in its language; an untranslated text is the English source."""
    catalog = load_catalog(email.language)
    days = max(1, math.ceil(context.lifetime_seconds / SECONDS_PER_DAY))
    return layout_message(
        email.recipient,
        Layout(
            subject=catalog.text(
                "You are invited to join an organization at %(application)s",
                application=context.application,
            ),
            before_link=catalog.text(
                "You were invited to join the organization %(organization)s. "
                "Open this link to see the invitation:",
                organization=email.organization_name,
            ),
            link=invitation_link(context.public_url, email.token),
            after_link=(
                catalog.text("The link can be used once and expires in %(days)d days.", days=days),
                catalog.text(
                    "To accept, sign in with this email address, or create an account with it "
                    "first. Nobody joins an organization without accepting."
                ),
                catalog.text("If you do not know this organization, ignore this email."),
            ),
            footer=catalog.text(
                "You received this email because someone invited this address to an "
                "organization at %(application)s.",
                application=context.application,
            ),
        ),
    )


async def queue_invitation(
    session: AsyncSession, email: InvitationEmail, context: InvitationEmailContext
) -> None:
    """Write the email and its job on the caller's session: it leaves after the commit only."""
    await queue_email(session, render_invitation(email, context))
