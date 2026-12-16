"""create the idempotency keys

`idempotency_keys`: the key of a request sent again (ADR-0068), one row per account and key, kept
24 hours (ADR-0079). It refers to the account that sent the key and to no organization: the route
of the request, which names the organization, is part of its fingerprint. The application role may
read, insert and delete rows, and write only the columns that hold a response; it may not change
the fingerprint or the owner of a key (ADR-0081).

Revision ID: 3f9a1c7e5b82
Revises: b8f567cc387c
Create Date: 2026-12-16 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3f9a1c7e5b82"
down_revision: str | Sequence[str] | None = "b8f567cc387c"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072), which the foreign key refers to.
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"

_RESPONSE_COLUMNS = "state, response_status, response_body, response_headers"


def upgrade() -> None:
    op.create_table(
        "idempotency_keys",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("response_status", sa.SmallInteger(), nullable=True),
        sa.Column("response_body", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("response_headers", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('in_progress', 'complete')", name=op.f("ck_idempotency_keys_state_known")
        ),
        sa.CheckConstraint(
            "(state = 'complete' AND response_status IS NOT NULL AND response_body IS NOT NULL"
            " AND response_headers IS NOT NULL) OR (state = 'in_progress'"
            " AND response_status IS NULL AND response_body IS NULL AND response_headers IS NULL)",
            name=op.f("ck_idempotency_keys_response_when_complete"),
        ),
        sa.CheckConstraint(
            "char_length(fingerprint) = 64",
            name=op.f("ck_idempotency_keys_fingerprint_is_sha256_hex"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_idempotency_keys_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("account_id", "key", name=op.f("pk_idempotency_keys")),
    )
    op.create_index(op.f("ix_idempotency_keys_created_at"), "idempotency_keys", ["created_at"])
    role = _application_role()
    op.execute(f"GRANT SELECT, INSERT, DELETE ON idempotency_keys TO {role}")
    op.execute(f"GRANT UPDATE ({_RESPONSE_COLUMNS}) ON idempotency_keys TO {role}")


def downgrade() -> None:
    op.drop_table("idempotency_keys")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
