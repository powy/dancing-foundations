"""create the project identity

The one-row table the start-up check reads to refuse another project's database (ADR-0080),
with the name of this project. A project derived from this foundation changes the name in
this revision before its first deployment (docs/starting-a-project.md).

Revision ID: accad2b8bbbd
Revises:
Create Date: 2026-12-12 13:08:49.620069
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "accad2b8bbbd"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("app",)
depends_on: str | Sequence[str] | None = None

PROJECT_NAME = "dancing"


def upgrade() -> None:
    op.create_table(
        "project_identity",
        sa.Column("singleton", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.CheckConstraint("singleton", name=op.f("ck_project_identity_single_row")),
        sa.PrimaryKeyConstraint("singleton", name=op.f("pk_project_identity")),
    )
    op.execute(
        sa.text("INSERT INTO project_identity (name) VALUES (:name)").bindparams(name=PROJECT_NAME)
    )
    # Rights are explicit (ADR-0081): the application role reads the name, nothing more.
    op.execute(f"GRANT SELECT ON project_identity TO {_application_role()}")
    # The start-up check also reads the revisions recorded in `alembic_version` (ADR-0080);
    # the table is the owner's, so the application role has no right on it otherwise.
    op.execute(f"GRANT SELECT ON alembic_version TO {_application_role()}")


def downgrade() -> None:
    # The role is quoted as an identifier by `_application_role`.
    op.execute(f"REVOKE SELECT ON alembic_version FROM {_application_role()}")  # noqa: S608
    op.drop_table("project_identity")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    # Quoted as an identifier: the name comes from configuration, not from this file.
    return op.get_context().dialect.identifier_preparer.quote(role)
