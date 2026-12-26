"""create the operators' pending sign-ins

Between the password and the second factor the server holds a sign-in that is not a session and
opens nothing else (ADR-0116, rule 8). It has a table of its own, so no reader of
`operator_sessions` has to tell the two apart (BKO-D45). The rights are in the next revision, as for
the operators' other tables (ADR-0114).

Revision ID: b61e08d3f7a4
Revises: c4f19d7a2b86
Create Date: 2026-12-24 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b61e08d3f7a4"
down_revision: str | Sequence[str] | None = "c4f19d7a2b86"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "operator_pending_sign_ins",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(token_hash) = 32",
            name=op.f("ck_operator_pending_sign_ins_token_hash_is_a_sha256"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name=op.f("ck_operator_pending_sign_ins_expires_after_creation"),
        ),
        sa.ForeignKeyConstraint(
            ["operator_id"],
            ["operators.id"],
            name=op.f("fk_operator_pending_sign_ins_operator_id_operators"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_pending_sign_ins")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_operator_pending_sign_ins_token_hash")),
    )
    op.create_index(
        op.f("ix_operator_pending_sign_ins_operator_id"),
        "operator_pending_sign_ins",
        ["operator_id"],
    )


def downgrade() -> None:
    op.drop_table("operator_pending_sign_ins")
