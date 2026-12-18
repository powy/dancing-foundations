"""let the application delete what it keeps for an account

The deletion of an account (C08) deletes its profile, its settings and the terms it accepted
(ADR-0072): the application role may now delete from `profiles`, `account_settings` and
`terms_acceptances`. No other table gains a right.

Revision ID: a4c8e1f6b039
Revises: 9d4a2b7e6c15
Create Date: 2026-12-17 21:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a4c8e1f6b039"
down_revision: str | Sequence[str] | None = "9d4a2b7e6c15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = "profiles, account_settings, terms_acceptances"


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON {TABLES} TO {_application_role()}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON {TABLES} FROM {_application_role()}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
