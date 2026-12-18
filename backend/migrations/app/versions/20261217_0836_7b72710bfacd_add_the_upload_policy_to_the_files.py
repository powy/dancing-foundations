"""add the upload policy to the files

Revision ID: 7b72710bfacd
Revises: 6c2e8f4a1d93
Create Date: 2026-12-17 08:36:25.636705
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b72710bfacd"
down_revision: str | Sequence[str] | None = "6c2e8f4a1d93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The use a file was announced for (ADR-0058): its limits and its transfer mode are read
    # from the server's policy of that name at each step, never from the request. Empty for a
    # file that no upload announced.
    op.add_column("files", sa.Column("upload_policy", sa.Text(), nullable=True))
    # Set once, atomically, by the one request that receives or completes the upload: a second
    # one is refused, so the content of a file is written by one request only (ADR-0058).
    op.add_column(
        "files", sa.Column("upload_started_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Added and validated at once, an exception ADR-0075 allows: the table is new, created two
    # revisions earlier, and holds no row wherever the scan could block writes, since the file
    # routes answer 503 until a storage directory is set, which only development does by default.
    op.execute(
        "-- squawk-ignore constraint-missing-not-valid\n"
        "ALTER TABLE files ADD CONSTRAINT ck_files_upload_policy_format"
        " CHECK (upload_policy IS NULL OR upload_policy ~ '^[a-z][a-z_]*$')"
    )

    # The application claims an upload, so it may write that one column more (ADR-0081).
    role = _application_role()
    op.execute(f"GRANT UPDATE (upload_started_at) ON files TO {role}")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_files_upload_policy_format"), "files", type_="check")
    op.drop_column("files", "upload_started_at")
    op.drop_column("files", "upload_policy")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
