"""grant the application role its rights on the operator tables

Only what the command that creates an operator and the two purges need (ADR-0081): there is no
right yet on the password hashes and the second factors, and an operator's row is never deleted.
The revision holds rights and nothing else, so a project that gives the backoffice a database role
of its own changes the rights without touching the tables (ADR-0114).

Revision ID: 8a3c6f1e5b29
Revises: 2d7e9b4c1f60
Create Date: 2026-12-24 19:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "8a3c6f1e5b29"
down_revision: str | Sequence[str] | None = "2d7e9b4c1f60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RIGHTS = {
    "operators": "SELECT, INSERT",
    "operator_invitations": "SELECT, INSERT, DELETE",
    "operator_sessions": "SELECT, DELETE",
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
