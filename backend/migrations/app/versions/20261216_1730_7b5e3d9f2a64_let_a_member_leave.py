"""let the application delete a membership

A member leaves, or is removed, by deleting the membership row (C11): nothing else keeps the
fact, and access ends with the row since the membership is read again on every request
(ADR-0044, ADR-0054). The application role may now delete from `memberships`; no other table gains
a right.

Revision ID: 7b5e3d9f2a64
Revises: 6a4d9e2b1c58
Create Date: 2026-12-16 17:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "7b5e3d9f2a64"
down_revision: str | Sequence[str] | None = "6a4d9e2b1c58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON memberships TO {_application_role()}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON memberships FROM {_application_role()}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
