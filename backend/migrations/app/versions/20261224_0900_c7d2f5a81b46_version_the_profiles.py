"""give the profiles a version and let the application change them

A profile is edited by its account: the display name is changed under the optimistic locking of
ADR-0067, so the row carries a version, added by each change. The default gives the existing rows
their first version, and lets the previous release go on inserting profiles without naming it
(ADR-0075). The application role may now update the name, the version and the time of the last
change, and nothing else of the row.

Revision ID: c7d2f5a81b46
Revises: e1b7c3a95d28
Create Date: 2026-12-24 09:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c7d2f5a81b46"
down_revision: str | Sequence[str] | None = "e1b7c3a95d28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The check is added and validated at once, an exception ADR-0075 allows: the constant default
    # satisfies it on every row, no populated production exists yet, and the scan that holds the
    # lock reads one short row per account.
    op.execute(
        "ALTER TABLE profiles"
        " ADD COLUMN version bigint NOT NULL DEFAULT 1"
        " CONSTRAINT ck_profiles_version_positive CHECK (version >= 1)"
    )
    op.execute(
        f"GRANT UPDATE (display_name, version, updated_at) ON profiles TO {_application_role()}"
    )


def downgrade() -> None:
    op.execute(
        f"REVOKE UPDATE (display_name, version, updated_at) ON profiles FROM {_application_role()}"
    )
    op.execute("ALTER TABLE profiles DROP COLUMN version")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
