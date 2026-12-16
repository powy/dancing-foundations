"""What the rest of the application uses of accounts: the sign-up, sign-in and password reset routes (ADR-0003, ADR-0072)."""

from app.platform.accounts.reset_routes import router as reset_router
from app.platform.accounts.routes import router
from app.platform.accounts.sign_in_routes import router as sign_in_router

__all__ = ["reset_router", "router", "sign_in_router"]
