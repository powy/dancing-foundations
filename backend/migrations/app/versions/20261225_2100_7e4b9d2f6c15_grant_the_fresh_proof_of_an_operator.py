"""grant the application role the instant of an operator's fresh proof

A second factor given again during a session moves the instant of its last proof (ADR-0116, rule
11). Rights and nothing else, like the revisions before (ADR-0114).

Revision ID: 7e4b9d2f6c15
Revises: 5f2c7a9e3d10
Create Date: 2026-12-25 21:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "7e4b9d2f6c15"
down_revision: str | Sequence[str] | None = "5f2c7a9e3d10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        f"GRANT UPDATE (second_factor_proved_at) ON operator_sessions TO {_application_role()}"
    )


def downgrade() -> None:
    op.execute(
        f"REVOKE UPDATE (second_factor_proved_at) ON operator_sessions FROM {_application_role()}"
    )


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
