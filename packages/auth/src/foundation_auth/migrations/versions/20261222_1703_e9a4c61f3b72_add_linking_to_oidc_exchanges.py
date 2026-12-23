"""add linking to the oidc exchanges

`oidc_exchanges` gets the purpose `link`: the explicit linking of a provider to the account of a
signed-in session (ADR-0070, point 2), which, like a re-authentication, names the session it
starts from.

This revision changes `oidc_exchanges` only: the previous one changed `auth_tokens`, and a
revision of its own for each table means no transaction locks both (ADR-0075, one sensitive
operation per revision; the return from a provider touches them in the other order). The new
checks are added `NOT VALID` here, which takes no long lock; a later revision validates them.
The table's rights do not change (ADR-0081).

Revision ID: e9a4c61f3b72
Revises: c5e2a9d47b18
Create Date: 2026-12-22 17:03:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e9a4c61f3b72"
down_revision: str | Sequence[str] | None = "c5e2a9d47b18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "-- squawk-ignore ban-drop-constraint\n"
        "ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_purpose_known"
    )
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_purpose_known CHECK "
        "(purpose IN ('sign_in', 'reauthenticate', 'link')) NOT VALID"
    )
    op.execute(
        "-- squawk-ignore ban-drop-constraint\n"
        "ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_session_matches_purpose"
    )
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_session_matches_purpose "
        "CHECK ((purpose IN ('reauthenticate', 'link')) = (session_id IS NOT NULL)) NOT VALID"
    )


def downgrade() -> None:
    op.execute("DELETE FROM oidc_exchanges WHERE purpose = 'link'")
    op.execute(
        "ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_session_matches_purpose"
    )
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_session_matches_purpose "
        "CHECK ((purpose = 'reauthenticate') = (session_id IS NOT NULL))"
    )
    op.execute("ALTER TABLE oidc_exchanges DROP CONSTRAINT ck_oidc_exchanges_purpose_known")
    op.execute(
        "ALTER TABLE oidc_exchanges ADD CONSTRAINT ck_oidc_exchanges_purpose_known CHECK "
        "(purpose IN ('sign_in', 'reauthenticate'))"
    )
