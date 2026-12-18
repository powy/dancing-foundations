"""let the application change the items

The edit of an item (C03, ADR-0062, ADR-0067): the application role may now update the four
columns an edit writes, the title, the description, the version and the instant of the change, and
no other: the owner, the author and the creation instant stay fixed whatever the code does
(ADR-0081). It still may not truncate the table.

Revision ID: b8f567cc387c
Revises: 5c1f9a3d7e24
Create Date: 2026-12-16 20:40:47.270602
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b8f567cc387c"
down_revision: str | Sequence[str] | None = "5c1f9a3d7e24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EDITED_COLUMNS = "title, description, version, updated_at"


def upgrade() -> None:
    op.execute(f"GRANT UPDATE ({_EDITED_COLUMNS}) ON items TO {_application_role()}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ({_EDITED_COLUMNS}) ON items FROM {_application_role()}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
