"""What the rest of the application uses of the operators (ADR-0003, ADR-0116)."""

from app.platform.operators.auth_routes import router as auth_router
from app.platform.operators.cookies import (
    enrollment_cookie,
    operator_session_cookie,
    pending_sign_in_cookie,
)
from app.platform.operators.factor_routes import router as factor_router
from app.platform.operators.fresh_proof_routes import require_fresh_proof
from app.platform.operators.fresh_proof_routes import router as fresh_proof_router
from app.platform.operators.invitation_emails import OperatorInvitationEmailContext
from app.platform.operators.invitations import (
    InvalidAddress,
    InvalidDisplayName,
    NewOperator,
    OperatorAlreadyExists,
    OperatorInvited,
    StartedInvitation,
    invite_operator,
    new_operator,
    operator_address,
)
from app.platform.operators.models import OperatorRole
from app.platform.operators.own_access_routes import router as own_access_router
from app.platform.operators.sign_in_routes import router as sign_in_router

__all__ = [
    "InvalidAddress",
    "InvalidDisplayName",
    "NewOperator",
    "OperatorAlreadyExists",
    "OperatorInvitationEmailContext",
    "OperatorInvited",
    "OperatorRole",
    "StartedInvitation",
    "auth_router",
    "enrollment_cookie",
    "factor_router",
    "fresh_proof_router",
    "invite_operator",
    "new_operator",
    "operator_address",
    "operator_session_cookie",
    "own_access_router",
    "pending_sign_in_cookie",
    "require_fresh_proof",
    "sign_in_router",
]
