"""grant the application role the token of an operator's session

A fresh proof gives the session a new token, so that one copied before it does not become freshly
proved (ADR-0116, BKO-D48). Rights and nothing else, like the revisions before (ADR-0114).

Revision ID: c4a81f6e0b57
Revises: 7e4b9d2f6c15
Create Date: 2026-12-25 23:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c4a81f6e0b57"
down_revision: str | Sequence[str] | None = "7e4b9d2f6c15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(f"GRANT UPDATE (token_hash) ON operator_sessions TO {_application_role()}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE (token_hash) ON operator_sessions FROM {_application_role()}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
