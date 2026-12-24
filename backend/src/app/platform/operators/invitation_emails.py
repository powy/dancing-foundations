"""The email that invites an operator: its text, from the shared catalogs, and its link (ADR-0116).

It carries the link and never the enrollment code, which the person who invites hands over another
way: a mailbox read by someone else enrolls nothing (BKO-R7). The texts are described in
`contract/emails/operator-invitation.md`.
"""

import datetime as dt
import math
from dataclasses import dataclass, field

from app.platform.email.api import EmailToSend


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
    raise NotImplementedError(math.ceil(email.lifetime / dt.timedelta(hours=1)), context)
