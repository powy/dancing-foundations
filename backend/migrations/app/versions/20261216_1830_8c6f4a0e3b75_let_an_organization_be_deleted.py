"""let the application delete an organization and its invitations

An owner deletes a team organization with all it holds (C11): its memberships, its invitations and
the row itself, in one transaction. The application role may now delete from `organizations` and
from `invitations`; `memberships` already allowed it. Deleting is never a cascade of the database:
the service deletes each table in turn (ADR-0044, ADR-0081).

Revision ID: 8c6f4a0e3b75
Revises: 7b5e3d9f2a64
Create Date: 2026-12-16 18:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "8c6f4a0e3b75"
down_revision: str | Sequence[str] | None = "7b5e3d9f2a64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON organizations, invitations TO {_application_role()}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON organizations, invitations FROM {_application_role()}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
