"""create the files

`files`: what the application knows of a stored object (ADR-0055, ADR-0059), one row per file,
owned by an organization (a composite key target, ADR-0044) and, for an account file, by an
account. The key is made from the identifiers and a check refuses another. A trigger keeps what a
row says about its object fixed: the key, the owner, the purpose and the name never change, a
file moves only forward (`pending`, `ready`, `deleting`), and once `ready` its size and type never
change and its hash is written once (ADR-0058: published bytes are immutable). The application
role may read, insert and delete rows and write only the columns a transition writes (ADR-0081).

Revision ID: 6c2e8f4a1d93
Revises: 3f9a1c7e5b82
Create Date: 2026-12-17 01:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6c2e8f4a1d93"
down_revision: str | Sequence[str] | None = "3f9a1c7e5b82"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072), which the foreign key refers to.
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"

_TRANSITION_COLUMNS = "state, size_bytes, detected_type, content_hash, updated_at"

_TRIGGER_FUNCTION = """
CREATE FUNCTION files_keep_published_description() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
        OR NEW.purpose IS DISTINCT FROM OLD.purpose
        OR NEW.account_id IS DISTINCT FROM OLD.account_id
        OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
        OR NEW.display_name IS DISTINCT FROM OLD.display_name
        OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a file keeps its identity, owner, key and name'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    -- An attachment stays in its organization; an account file may move to the account's new
    -- personal organization, its key not containing the organization (ADR-0055).
    IF NEW.organization_id IS DISTINCT FROM OLD.organization_id AND OLD.account_id IS NULL THEN
        RAISE EXCEPTION 'a file keeps its identity, owner, key and name'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NOT ((OLD.state = 'pending' AND NEW.state IN ('pending', 'ready', 'deleting'))
        OR (OLD.state = 'ready' AND NEW.state IN ('ready', 'deleting'))
        OR (OLD.state = 'deleting' AND NEW.state = 'deleting')) THEN
        RAISE EXCEPTION 'a file moves forward: pending, ready, deleting'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.state <> 'pending' AND (
        NEW.size_bytes IS DISTINCT FROM OLD.size_bytes
        OR NEW.detected_type IS DISTINCT FROM OLD.detected_type
        OR (OLD.content_hash IS NOT NULL AND NEW.content_hash IS DISTINCT FROM OLD.content_hash)
    ) THEN
        RAISE EXCEPTION 'what a published file says of its content does not change'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("detected_type", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), server_default="pending", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'ready', 'deleting')", name=op.f("ck_files_state_known")
        ),
        sa.CheckConstraint("purpose ~ '^[a-z][a-z_]*$'", name=op.f("ck_files_purpose_format")),
        sa.CheckConstraint(
            "(purpose = 'attachment') = (account_id IS NULL)", name=op.f("ck_files_purpose_account")
        ),
        sa.CheckConstraint(
            "(account_id IS NULL AND storage_key = 'org/' || organization_id::text || '/' || id::text)"
            " OR (account_id IS NOT NULL AND storage_key = 'account/' || account_id::text || '/' || id::text)",
            name=op.f("ck_files_storage_key_from_owner"),
        ),
        sa.CheckConstraint(
            "char_length(display_name) BETWEEN 1 AND 255", name=op.f("ck_files_display_name_length")
        ),
        sa.CheckConstraint(
            "size_bytes IS NULL OR size_bytes >= 0", name=op.f("ck_files_size_not_negative")
        ),
        sa.CheckConstraint(
            "content_hash IS NULL OR content_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_files_content_hash_sha256_hex"),
        ),
        sa.CheckConstraint(
            "state <> 'pending' OR (size_bytes IS NULL AND detected_type IS NULL"
            " AND content_hash IS NULL)",
            name=op.f("ck_files_pending_has_no_content"),
        ),
        sa.CheckConstraint(
            "state <> 'ready' OR (size_bytes IS NOT NULL AND detected_type IS NOT NULL)",
            name=op.f("ck_files_ready_has_size_and_type"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_files_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_files_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_files")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_files_storage_key")),
        sa.UniqueConstraint("organization_id", "id", name=op.f("uq_files_organization_id_id")),
    )
    op.create_index(op.f("ix_files_state_created_at"), "files", ["state", "created_at"])
    op.create_index(op.f("ix_files_account_id"), "files", ["account_id"])
    op.execute(_TRIGGER_FUNCTION)
    op.execute(
        "CREATE TRIGGER files_keep_published_description BEFORE UPDATE ON files"
        " FOR EACH ROW EXECUTE FUNCTION files_keep_published_description()"
    )
    role = _application_role()
    op.execute(f"GRANT SELECT, INSERT, DELETE ON files TO {role}")
    op.execute(f"GRANT UPDATE ({_TRANSITION_COLUMNS}) ON files TO {role}")


def downgrade() -> None:
    op.drop_table("files")
    op.execute("DROP FUNCTION files_keep_published_description()")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
