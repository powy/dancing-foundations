"""grant the application role what the enrollment of an operator writes

Accepting an invitation stores the password and marks the invitation; the authenticator is
replaced until it is confirmed, which activates the operator (ADR-0116). The password hashes can
be written and not read: no code reads them yet. Only the columns that change can be updated, so
the role cannot give an operator another email or another role. Rights and nothing else, like the revision before
(ADR-0114).

Revision ID: c4f19d7a2b86
Revises: 8a3c6f1e5b29
Create Date: 2026-12-24 21:20:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c4f19d7a2b86"
down_revision: str | Sequence[str] | None = "8a3c6f1e5b29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RIGHTS = {
    "operators": "UPDATE (status, version, updated_at)",
    "operator_credentials": "INSERT",
    "operator_factors": "SELECT, INSERT, UPDATE (last_accepted_step), DELETE",
    "operator_invitations": "UPDATE (accepted_at, token_hash)",
}


def upgrade() -> None:
    role = _application_role()
    for table, rights in RIGHTS.items():
        op.execute(f"GRANT {rights} ON {table} TO {role}")


def downgrade() -> None:
    role = _application_role()
    for table, rights in RIGHTS.items():
        op.execute(f"REVOKE {rights} ON {table} FROM {role}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
