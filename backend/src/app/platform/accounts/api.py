"""What the rest of the application uses of accounts: the sign-up, sign-in, password reset and re-authentication routes (ADR-0003, ADR-0072)."""

from app.platform.accounts.account_routes import router as account_router
from app.platform.accounts.auth_emails import EmailContext, OutboxEmails
from app.platform.accounts.deletion import (
    DELETE_ACCOUNT,
    DeleteAccountArguments,
    OwnsTeamOrganizations,
    delete_account_data,
)
from app.platform.accounts.deletion_routes import router as deletion_router
from app.platform.accounts.email_change_routes import router as email_change_router
from app.platform.accounts.oidc.adapter import OidcAdapter
from app.platform.accounts.oidc.adapter import create_adapter as create_oidc_adapter
from app.platform.accounts.oidc_routes import router as oidc_router
from app.platform.accounts.operations import (
    AccountSummary,
    Done,
    NoPublicUrl,
    NoSuchAccount,
    WrongStatus,
    block_account,
    find_account_by_email,
    find_account_by_id,
    revoke_sessions,
    start_account_deletion,
    unblock_account,
)
from app.platform.accounts.profiles import create_profile
from app.platform.accounts.reauthentication_routes import router as reauthentication_router
from app.platform.accounts.recent_authentication import (
    require_recent_authentication,
    require_session,
)
from app.platform.accounts.reset_routes import router as reset_router
from app.platform.accounts.routes import router
from app.platform.accounts.settings_routes import router as settings_router
from app.platform.accounts.sign_in_routes import router as sign_in_router
from app.platform.accounts.sign_out_everywhere_routes import router as sign_out_everywhere_router
from app.platform.accounts.terms import record_acceptance

__all__ = [
    "DELETE_ACCOUNT",
    "AccountSummary",
    "DeleteAccountArguments",
    "Done",
    "EmailContext",
    "NoPublicUrl",
    "NoSuchAccount",
    "OutboxEmails",
    "OwnsTeamOrganizations",
    "WrongStatus",
    "account_router",
    "block_account",
    "find_account_by_email",
    "find_account_by_id",
    "revoke_sessions",
    "start_account_deletion",
    "unblock_account",
    "delete_account_data",
    "deletion_router",
    "OidcAdapter",
    "create_oidc_adapter",
    "create_profile",
    "record_acceptance",
    "email_change_router",
    "oidc_router",
    "reauthentication_router",
    "require_recent_authentication",
    "require_session",
    "reset_router",
    "router",
    "settings_router",
    "sign_in_router",
    "sign_out_everywhere_router",
]
