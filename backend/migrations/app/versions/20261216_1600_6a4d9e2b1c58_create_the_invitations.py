"""create the invitations

An invitation offers an email address a role in an organization (C11). The token of its link is
stored hashed only; the sender stays on the row, since the invitation holds only while the sender
may still invite. The application role may write rows and change what sending again, accepting and
revoking change; the address and the role of an invitation never change (ADR-0081).

Revision ID: 6a4d9e2b1c58
Revises: 5f3a8c1d7e24
Create Date: 2026-12-16 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6a4d9e2b1c58"
down_revision: str | Sequence[str] | None = "5f3a8c1d7e24"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072), which the foreign key refers to.
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("invited_by", sa.Uuid(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "role IN ('owner', 'admin', 'member')", name=op.f("ck_invitations_role_is_known")
        ),
        sa.CheckConstraint(
            "length(token_hash) = 32", name=op.f("ck_invitations_token_hash_is_a_sha256")
        ),
        sa.CheckConstraint(
            "accepted_at IS NULL OR revoked_at IS NULL",
            name=op.f("ck_invitations_accepted_or_revoked_not_both"),
        ),
        sa.ForeignKeyConstraint(
            ["invited_by"], ["accounts.id"], name=op.f("fk_invitations_invited_by_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_invitations_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invitations")),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_invitations_organization_id_id")
        ),
        sa.UniqueConstraint("token_hash", name=op.f("uq_invitations_token_hash")),
    )
    op.create_index(
        "uq_invitations_one_open_per_address",
        "invitations",
        ["organization_id", "email"],
        unique=True,
        postgresql_where=sa.text("accepted_at IS NULL AND revoked_at IS NULL"),
    )
    # An account's deletion looks its sent invitations up by sender, like its memberships.
    op.create_index(op.f("ix_invitations_invited_by"), "invitations", ["invited_by"])
    # Rights are explicit (ADR-0081). Sending again replaces the token, the time and the sender;
    # accepting and revoking set their time. Nothing is deleted until the purge is built.
    role = _application_role()
    op.execute(f"GRANT SELECT, INSERT ON invitations TO {role}")
    op.execute(
        "GRANT UPDATE (token_hash, invited_by, expires_at, accepted_at, revoked_at)"
        f" ON invitations TO {role}"
    )


def downgrade() -> None:
    op.drop_table("invitations")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
