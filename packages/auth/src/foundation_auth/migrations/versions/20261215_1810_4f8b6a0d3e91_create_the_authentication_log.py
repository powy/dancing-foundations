"""create the authentication log

`auth_events`: sign-ins, failures, password changes and revocations (ADR-0017, ADR-0072). It
follows the rules of a log (ADR-0081): the application role may read and insert, nothing else;
no foreign key points to or from it, so deleting an account never erases its events; the
recording date belongs to the database (a trigger overwrites any value an insert supplies); and
the only way to delete a line is `purge_auth_events`, which removes lines older than 12 months
and nothing else. The 12 months are in the function: changing them is a new revision (ADR-0079).

Revision ID: 4f8b6a0d3e91
Revises: a7d4e2c19b53
Create Date: 2026-12-15 18:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "4f8b6a0d3e91"
down_revision: str | Sequence[str] | None = "a7d4e2c19b53"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SET_RECORDED_AT = """
CREATE FUNCTION auth_events_set_recorded_at() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    NEW.recorded_at := now();
    RETURN NEW;
END
$$
"""

# At most 10000 lines per call, whatever the caller asks.
PURGE = """
CREATE FUNCTION purge_auth_events(batch_size integer) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET TimeZone = 'UTC'
AS $$
DECLARE
    removed integer;
BEGIN
    WITH doomed AS (
        SELECT id FROM public.auth_events
        WHERE recorded_at < now() - interval '12 months'
        ORDER BY recorded_at
        LIMIT least(greatest(batch_size, 1), 10000)
    )
    DELETE FROM public.auth_events AS e USING doomed AS d WHERE e.id = d.id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$
"""


def upgrade() -> None:
    op.create_table(
        "auth_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        # When it happened (the application's clock) and when it was written (the database's).
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("actor_type", sa.Text(), nullable=False),
        # No foreign key: the log outlives the account (ADR-0077, ADR-0081). Empty when the
        # actor is unknown, such as a failed sign-in for an address with no account.
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=True),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("operation_id", sa.Uuid(), nullable=True),
        # Only the fields the action code allows (contract/stored-formats.md): no address, no
        # password, no token.
        sa.Column(
            "details",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column("trace_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "actor_type IN ('account', 'system')", name=op.f("ck_auth_events_actor_type_known")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(details) = 'object'", name=op.f("ck_auth_events_details_is_object")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_events")),
    )
    # The purge counts from the recording date.
    op.create_index(
        op.f("ix_auth_events_recorded_at"), "auth_events", ["recorded_at"], unique=False
    )

    op.execute(SET_RECORDED_AT)
    op.execute(
        "CREATE TRIGGER auth_events_recorded_at BEFORE INSERT ON auth_events "
        "FOR EACH ROW EXECUTE FUNCTION auth_events_set_recorded_at()"
    )
    op.execute(PURGE)
    # Created and restricted in the same transaction (ADR-0081): nothing but the application
    # role may run it.
    role = _application_role()
    op.execute("REVOKE ALL ON FUNCTION purge_auth_events(integer) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION purge_auth_events(integer) TO {role}")
    op.execute(f"GRANT SELECT, INSERT ON auth_events TO {role}")


def downgrade() -> None:
    op.execute("DROP FUNCTION purge_auth_events(integer)")
    op.drop_table("auth_events")
    op.execute("DROP FUNCTION auth_events_set_recorded_at()")


def _application_role() -> str:
    # `env.py` reads the name from the configuration and hands it over (ADR-0081).
    configuration = op.get_context().config
    role = None if configuration is None else configuration.attributes.get("application_role")
    if role is None:
        raise RuntimeError("APP_DATABASE_APPLICATION_ROLE is not set: rights go to that role")
    return op.get_context().dialect.identifier_preparer.quote(role)
