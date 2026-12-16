"""create the organizations, their memberships and the profiles

The application's side of an account (ADR-0072): its profile, and the organization every account
receives at sign-up with the membership that makes the account its owner (ADR-0044, ADR-0054).
They refer to the package's `accounts`, so the revision runs after the package's.

Revision ID: 3d8f1b6c4a75
Revises: 9c2e5b7a1d34
Create Date: 2026-12-15 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3d8f1b6c4a75"
down_revision: str | Sequence[str] | None = "9c2e5b7a1d34"
branch_labels: str | Sequence[str] | None = None
# The package's revision that creates `accounts` (ADR-0072).
depends_on: str | Sequence[str] | None = "a7d4e2c19b53"


def upgrade() -> None:
    op.create_table(
        "profiles",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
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
        sa.CheckConstraint("display_name <> ''", name=op.f("ck_profiles_display_name_not_empty")),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_profiles_account_id_accounts")
        ),
        sa.PrimaryKeyConstraint("account_id", name=op.f("pk_profiles")),
    )
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("is_personal", sa.Boolean(), nullable=False),
        sa.Column("personal_account_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "is_personal = (personal_account_id IS NOT NULL)",
            name=op.f("ck_organizations_personal_has_its_account"),
        ),
        sa.CheckConstraint(
            "(is_personal AND name IS NULL) OR (NOT is_personal AND name IS NOT NULL AND name <> '')",
            name=op.f("ck_organizations_name_follows_the_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["personal_account_id"],
            ["accounts.id"],
            name=op.f("fk_organizations_personal_account_id_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.UniqueConstraint(
            "personal_account_id", name=op.f("uq_organizations_personal_account_id")
        ),
    )
    op.create_table(
        "memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('owner', 'admin', 'member')", name=op.f("ck_memberships_role_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], name=op.f("fk_memberships_account_id_accounts")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_memberships_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memberships")),
        sa.UniqueConstraint(
            "organization_id", "id", name=op.f("uq_memberships_organization_id_id")
        ),
        sa.UniqueConstraint(
            "organization_id", "account_id", name=op.f("uq_memberships_organization_id_account_id")
        ),
    )
    op.create_index(op.f("ix_memberships_account_id"), "memberships", ["account_id"])
    # Rights are explicit (ADR-0081): written and read for now; a change or a deletion is granted
    # by the work that needs it.
    role = _application_role()
    for table in ("profiles", "organizations", "memberships"):
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {role}")


def downgrade() -> None:
    op.drop_table("memberships")
    op.drop_table("organizations")
    op.drop_table("profiles")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
