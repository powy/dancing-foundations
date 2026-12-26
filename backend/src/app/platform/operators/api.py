"""What the rest of the application uses of the operators (ADR-0003, ADR-0116)."""

from app.platform.operators.auth_routes import enrollment_cookie
from app.platform.operators.auth_routes import router as auth_router
from app.platform.operators.invitation_emails import OperatorInvitationEmailContext
from app.platform.operators.invitations import (
    InvalidAddress,
    InvalidDisplayName,
    NewOperator,
    OperatorAlreadyExists,
    OperatorInvited,
    invite_operator,
    new_operator,
    operator_address,
)
from app.platform.operators.models import OperatorRole

__all__ = [
    "InvalidAddress",
    "InvalidDisplayName",
    "NewOperator",
    "OperatorAlreadyExists",
    "OperatorInvitationEmailContext",
    "OperatorInvited",
    "OperatorRole",
    "auth_router",
    "enrollment_cookie",
    "invite_operator",
    "new_operator",
    "operator_address",
]
