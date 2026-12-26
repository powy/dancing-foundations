"""grant the application role what the sign-in of an operator reads and writes

The password hash is read to check a password and replaced when its parameters are old; a
recovery code used is taken out of its row; the sign-in writes its session and its instant, and a
session its last use (ADR-0116). Rights and nothing else, like the revisions before (ADR-0114).

Revision ID: 5f2c7a9e3d10
Revises: b61e08d3f7a4
Create Date: 2026-12-24 23:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "5f2c7a9e3d10"
down_revision: str | Sequence[str] | None = "b61e08d3f7a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RIGHTS = {
    "operators": "UPDATE (last_sign_in_at)",
    "operator_credentials": "SELECT, UPDATE (password_hash, updated_at)",
    "operator_factors": "UPDATE (recovery_code_hashes)",
    "operator_pending_sign_ins": "SELECT, INSERT, DELETE",
    "operator_sessions": "INSERT, UPDATE (last_seen_at)",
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
