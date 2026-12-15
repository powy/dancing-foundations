"""Imports every model, so that migrations and relationships see them all (docs/architecture.md).

Only this module and the migrations import the models of other modules. A model added to the
application is imported here.
"""

from app.core.database import Base
from app.core.identity import ProjectIdentity
from app.platform.accounts.models import TermsAcceptance
from app.platform.email.models import EmailOutbox

__all__ = ["Base", "EmailOutbox", "ProjectIdentity", "TermsAcceptance"]
