"""create the rate limit counters

`rate_limit_counters`: one row per key and fixed window, holding how many attempts the key made in
it (ADR-0085, rules 1 and 2). An attempt inserts the row or adds one to it in a single statement,
so every copy of the application shares the count. The key is a keyed fingerprint (HMAC) built by
the application, never an address or an email in clear; the row is personal data and is kept for a
day after its window ends (ADR-0079).

Rights are explicit (ADR-0081): the application role may read, insert and update, and may not
delete; rows of ended windows go through `purge_rate_limit_counters`, which takes at most 10000
per call and only rows whose window ended more than 24 hours ago. The 24 hours are in the
function: changing them is a new revision.

Revision ID: 9e2c7b41d6a8
Revises: 4f8b6a0d3e91
Create Date: 2026-12-16 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9e2c7b41d6a8"
down_revision: str | Sequence[str] | None = "4f8b6a0d3e91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURGE = """
CREATE FUNCTION purge_rate_limit_counters(batch_size integer) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET TimeZone = 'UTC'
AS $$
DECLARE
    removed integer;
BEGIN
    WITH doomed AS (
        SELECT key, window_start FROM public.rate_limit_counters
        WHERE window_end < clock_timestamp() - interval '24 hours'
        ORDER BY window_end
        LIMIT least(greatest(batch_size, 1), 10000)
    )
    DELETE FROM public.rate_limit_counters AS c USING doomed AS d
    WHERE c.key = d.key AND c.window_start = d.window_start;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "rate_limit_counters",
        # The kind of operation, the kind of key and the fingerprint of its value, in one text.
        sa.Column("key", sa.Text(), nullable=False),
        # The window is cut from the database's clock, so every copy agrees (ADR-0085, rule 2).
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("count > 0", name=op.f("ck_rate_limit_counters_count_positive")),
        sa.CheckConstraint(
            "window_end > window_start", name=op.f("ck_rate_limit_counters_window_ordered")
        ),
        sa.PrimaryKeyConstraint("key", "window_start", name=op.f("pk_rate_limit_counters")),
    )
    # The purge walks the rows by the end of their window.
    op.create_index(
        op.f("ix_rate_limit_counters_window_end"),
        "rate_limit_counters",
        ["window_end"],
        unique=False,
    )
    op.execute(PURGE)
    role = _application_role()
    op.execute("REVOKE ALL ON FUNCTION purge_rate_limit_counters(integer) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION purge_rate_limit_counters(integer) TO {role}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON rate_limit_counters TO {role}")


def downgrade() -> None:
    op.execute("DROP FUNCTION purge_rate_limit_counters(integer)")
    op.drop_table("rate_limit_counters")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
