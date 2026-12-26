"""The package's tables as SQLAlchemy Core tables, for the statements its services write.

These describe the columns the services read and write; the schema itself is made by the
package's migrations (`migrations/versions/`), and `contract/schema.sql` is its snapshot. The
metadata here is the package's own: the application's `Base.metadata` never holds these tables, so
its autogeneration cannot propose to create or drop them (ADR-0011).
"""

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    LargeBinary,
    MetaData,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

auth_metadata = MetaData()

accounts = Table(
    "accounts",
    auth_metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("status", Text),
    Column("email", Text),
    Column("email_verified_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("updated_at", DateTime(timezone=True)),
    Column("deleted_at", DateTime(timezone=True)),
    Column("last_active_at", DateTime(timezone=True)),
    Column("inactivity_warned_at", DateTime(timezone=True)),
)

sign_in_methods = Table(
    "sign_in_methods",
    auth_metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("account_id", UUID(as_uuid=True)),
    Column("issuer", Text),
    Column("subject", Text),
)

credentials = Table(
    "credentials",
    auth_metadata,
    Column("sign_in_method_id", UUID(as_uuid=True), primary_key=True),
    Column("password_hash", Text),
)

sessions = Table(
    "sessions",
    auth_metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("account_id", UUID(as_uuid=True)),
    Column("token_hash", LargeBinary),
    Column("transport", Text),
    Column("client_name", Text),
    Column("aal", BigInteger),
    Column("created_at", DateTime(timezone=True)),
    Column("last_seen_at", DateTime(timezone=True)),
    Column("reauthenticated_at", DateTime(timezone=True)),
    Column("expires_at", DateTime(timezone=True)),
    Column("revoked_at", DateTime(timezone=True)),
)

auth_tokens = Table(
    "auth_tokens",
    auth_metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("purpose", Text),
    Column("token_hash", LargeBinary),
    Column("account_id", UUID(as_uuid=True)),
    Column("email", Text),
    Column("language", Text),
    Column("issuer", Text),
    Column("subject", Text),
    Column("browser_hash", LargeBinary),
    Column("created_at", DateTime(timezone=True)),
    Column("expires_at", DateTime(timezone=True)),
    Column("consumed_at", DateTime(timezone=True)),
)

auth_factors = Table(
    "auth_factors",
    auth_metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("account_id", UUID(as_uuid=True)),
)

auth_events = Table(
    "auth_events",
    auth_metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("occurred_at", DateTime(timezone=True)),
    Column("actor_type", Text),
    Column("actor_id", UUID(as_uuid=True)),
    Column("action", Text),
    Column("target_type", Text),
    Column("target_id", UUID(as_uuid=True)),
    Column("details", JSONB),
    Column("request_id", Text),
    Column("trace_id", Text),
)

oidc_exchanges = Table(
    "oidc_exchanges",
    auth_metadata,
    Column("state_hash", LargeBinary, primary_key=True),
    Column("purpose", Text),
    Column("nonce", Text),
    Column("code_verifier", Text),
    Column("browser_hash", LargeBinary),
    Column("session_id", UUID(as_uuid=True)),
    Column("created_at", DateTime(timezone=True)),
    Column("expires_at", DateTime(timezone=True)),
    Column("consumed_at", DateTime(timezone=True)),
)

rate_limit_counters = Table(
    "rate_limit_counters",
    auth_metadata,
    Column("key", Text, primary_key=True),
    Column("window_start", DateTime(timezone=True), primary_key=True),
    Column("window_end", DateTime(timezone=True)),
    Column("count", BigInteger),
)
