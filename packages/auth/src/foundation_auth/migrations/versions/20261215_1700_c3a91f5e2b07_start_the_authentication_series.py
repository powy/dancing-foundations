"""start the authentication series

The first revision of the package's own series, labeled `auth` (ADR-0011, ADR-0046). It creates
nothing: it gives the series its place beside the application's, so that the start-up check
compares both (ADR-0080). The package's tables arrive in the revisions after it. A published
revision of the package is never modified or removed (ADR-0011).

Revision ID: c3a91f5e2b07
Revises:
Create Date: 2026-12-15 17:00:00.000000
"""

from collections.abc import Sequence

revision: str = "c3a91f5e2b07"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("auth",)
# The series does not need the application's. An application revision that refers to the
# package's tables declares `depends_on = "<revision of this series>"` (ADR-0011).
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
