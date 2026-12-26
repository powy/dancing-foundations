"""add re-authentication codes to the auth tokens

`auth_tokens` gets the purpose `reauthentication_code`: the code sent to the address of an
account that has no password, which proves the identity of the person signed in (ADR-0070,
point 1). Its row is that of any other token of an account; what differs is how its hash is
made (`contract/stored-formats.md`).

The new check is added `NOT VALID` here, which takes no long lock; the next revision validates it
(ADR-0075). The table's rights do not change (ADR-0081).

Revision ID: a3c7e91b5d24
Revises: d7f3b0a15e29
Create Date: 2026-12-24 12:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a3c7e91b5d24"
down_revision: str | Sequence[str] | None = "d7f3b0a15e29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "-- squawk-ignore ban-drop-constraint\n"
        "ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_purpose_known"
    )
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_purpose_known CHECK "
        "(purpose IN ('sign_up', 'oidc_sign_up', 'email_change', 'password_reset', "
        "'reauthentication_code')) NOT VALID"
    )


def downgrade() -> None:
    op.execute("DELETE FROM auth_tokens WHERE purpose = 'reauthentication_code'")
    op.execute("ALTER TABLE auth_tokens DROP CONSTRAINT ck_auth_tokens_purpose_known")
    op.execute(
        "ALTER TABLE auth_tokens ADD CONSTRAINT ck_auth_tokens_purpose_known CHECK "
        "(purpose IN ('sign_up', 'oidc_sign_up', 'email_change', 'password_reset'))"
    )
