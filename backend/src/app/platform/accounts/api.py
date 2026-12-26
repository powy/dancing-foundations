"""What the rest of the application uses of accounts: the sign-up, sign-in, password reset and re-authentication routes (ADR-0003, ADR-0072)."""

from app.platform.accounts.account_routes import router as account_router
from app.platform.accounts.account_settings import read_settings
from app.platform.accounts.auth_emails import EmailContext, OutboxEmails
from app.platform.accounts.bearer_sign_in_routes import router as bearer_sign_in_router
from app.platform.accounts.data_export import (
    ARCHIVE_TYPE,
    GENERATE_DATA_EXPORT,
    GenerateDataExportArguments,
)
from app.platform.accounts.deletion import (
    DELETE_ACCOUNT,
    DeleteAccountArguments,
    OwnsTeamOrganizations,
    delete_account_data,
)
from app.platform.accounts.deletion_routes import router as deletion_router
from app.platform.accounts.email_change_routes import router as email_change_router
from app.platform.accounts.export_data import (
    AccountExport,
    account_may_be_exported,
    read_account_for_export,
)
from app.platform.accounts.export_routes import router as export_router
from app.platform.accounts.inactivity_emails import (
    InactivityWarningEmail,
    queue_inactivity_warning,
)
from app.platform.accounts.oidc.adapter import OidcAdapter
from app.platform.accounts.oidc.adapter import create_adapter as create_oidc_adapter
from app.platform.accounts.oidc_routes import router as oidc_router
from app.platform.accounts.oidc_sign_up_routes import router as oidc_sign_up_router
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
from app.platform.accounts.profile_routes import router as profile_router
from app.platform.accounts.profiles import create_profile
from app.platform.accounts.reauthentication_code_routes import (
    router as reauthentication_code_router,
)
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
    "ARCHIVE_TYPE",
    "AccountExport",
    "DELETE_ACCOUNT",
    "AccountSummary",
    "DeleteAccountArguments",
    "Done",
    "GENERATE_DATA_EXPORT",
    "InactivityWarningEmail",
    "GenerateDataExportArguments",
    "EmailContext",
    "NoPublicUrl",
    "NoSuchAccount",
    "OutboxEmails",
    "OwnsTeamOrganizations",
    "WrongStatus",
    "account_may_be_exported",
    "account_router",
    "bearer_sign_in_router",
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
    "profile_router",
    "queue_inactivity_warning",
    "read_account_for_export",
    "read_settings",
    "record_acceptance",
    "email_change_router",
    "export_router",
    "oidc_router",
    "oidc_sign_up_router",
    "reauthentication_code_router",
    "reauthentication_router",
    "require_recent_authentication",
    "require_session",
    "reset_router",
    "router",
    "settings_router",
    "sign_in_router",
    "sign_out_everywhere_router",
]
