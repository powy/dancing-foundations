"""Imports every model, so that migrations and relationships see them all (docs/architecture.md).

Only this module and the migrations import the models of other modules. A model added to the
application is imported here.
"""

from app.core.database import Base
from app.core.identity import ProjectIdentity
from app.features.items.attachment_models import ItemAttachment
from app.features.items.models import Item
from app.platform.accounts.models import Profile, TermsAcceptance
from app.platform.audit.models import AuditEvent
from app.platform.email.models import EmailDeliverability, EmailOutbox
from app.platform.files.models import File
from app.platform.idempotency.models import IdempotencyKey
from app.platform.operators.models import (
    Operator,
    OperatorCredential,
    OperatorFactor,
    OperatorInvitation,
    OperatorPendingSignIn,
    OperatorSession,
)
from app.platform.organizations.models import Membership, Organization
from app.platform.webhooks.models import WebhookEvent

__all__ = [
    "AuditEvent",
    "Base",
    "EmailDeliverability",
    "EmailOutbox",
    "File",
    "IdempotencyKey",
    "Item",
    "ItemAttachment",
    "Membership",
    "Operator",
    "OperatorCredential",
    "OperatorFactor",
    "OperatorInvitation",
    "OperatorPendingSignIn",
    "OperatorSession",
    "Organization",
    "Profile",
    "ProjectIdentity",
    "TermsAcceptance",
    "WebhookEvent",
]
