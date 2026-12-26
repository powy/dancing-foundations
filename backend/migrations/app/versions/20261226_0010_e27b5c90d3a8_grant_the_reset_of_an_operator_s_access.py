"""grant the application role the deletion of an operator's password

A reset of an operator's access discards the password with everything else that signs in; the other
tables it deletes from already allow it (ADR-0116, rule 9). Rights and nothing else, like the
revisions before (ADR-0114).

Revision ID: e27b5c90d3a8
Revises: c4a81f6e0b57
Create Date: 2026-12-26 00:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e27b5c90d3a8"
down_revision: str | Sequence[str] | None = "c4a81f6e0b57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON operator_credentials TO {_application_role()}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON operator_credentials FROM {_application_role()}")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
