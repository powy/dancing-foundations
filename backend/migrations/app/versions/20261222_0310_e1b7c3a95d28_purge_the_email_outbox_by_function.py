"""purge the finished rows of the email outbox through a function

The purge of the outbox (ADR-0079) removes the rows sent or failed `retention_days` ago. The
application role keeps no right to delete from `email_outbox`: like the logs, the rows go through
a function that deletes nothing else, so a queued email, which still has to leave, is never
removed whatever the caller asks (ADR-0081). At most 10000 rows per call.

Revision ID: e1b7c3a95d28
Revises: a4c8e1f6b039
Create Date: 2026-12-22 03:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e1b7c3a95d28"
down_revision: str | Sequence[str] | None = "a4c8e1f6b039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURGE = """
CREATE FUNCTION purge_email_outbox(batch_size integer, retention_days integer) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    removed integer;
BEGIN
    WITH doomed AS (
        SELECT id FROM public.email_outbox
        WHERE status IN ('sent', 'failed')
          AND finished_at < clock_timestamp() - make_interval(days => greatest(retention_days, 1))
        ORDER BY finished_at
        LIMIT least(greatest(batch_size, 1), 10000)
    )
    DELETE FROM public.email_outbox AS e USING doomed AS d WHERE e.id = d.id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$
"""


def upgrade() -> None:
    op.execute(PURGE)
    op.execute("REVOKE ALL ON FUNCTION purge_email_outbox(integer, integer) FROM PUBLIC")
    op.execute(
        f"GRANT EXECUTE ON FUNCTION purge_email_outbox(integer, integer) TO {_application_role()}"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION purge_email_outbox(integer, integer)")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
