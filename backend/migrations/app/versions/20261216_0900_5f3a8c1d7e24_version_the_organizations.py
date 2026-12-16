"""give the organizations a version and let the application change them

An organization is edited by people: its name is changed under the optimistic locking of ADR-0067,
so it carries a version, added by each change, and the time of the last one. The application role
may now update the name and these two columns, and the role of a membership; the second grant is
what a shared lock on a membership row needs (ADR-0054), and the change of a role is the work
that comes next (C11).

Revision ID: 5f3a8c1d7e24
Revises: 4e9a2c6d8b13
Create Date: 2026-12-16 09:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "5f3a8c1d7e24"
down_revision: str | Sequence[str] | None = "4e9a2c6d8b13"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE organizations"
        " ADD COLUMN version integer NOT NULL DEFAULT 1"
        " CONSTRAINT ck_organizations_version_positive CHECK (version >= 1),"
        " ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now()"
    )
    role = _application_role()
    # Column rights only: the name and the two columns above, and a membership's role.
    op.execute(f"GRANT UPDATE (name, version, updated_at) ON organizations TO {role}")
    op.execute(f"GRANT UPDATE (role) ON memberships TO {role}")


def downgrade() -> None:
    role = _application_role()
    op.execute(f"REVOKE UPDATE (role) ON memberships FROM {role}")
    op.execute(f"REVOKE UPDATE (name, version, updated_at) ON organizations FROM {role}")
    op.execute("ALTER TABLE organizations DROP COLUMN updated_at, DROP COLUMN version")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
