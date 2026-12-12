"""Alembic's environment: how a migration reaches the database (ADR-0011, ADR-0075, ADR-0081).

Migrations run as the owner role, from `APP_MIGRATION_DATABASE_URL`; the application role
cannot create a table. The metadata is the one of every model of the application.
"""

from alembic import context
from sqlalchemy import NullPool, create_engine
from sqlalchemy.engine import Connection

from app.core.config import load_settings
from app.core.database import UTC_CONNECTION_OPTIONS
from app.db.models import Base

# Every revision gets a short wait for locks, so an `ALTER TABLE` queued behind a long
# transaction fails instead of blocking every query behind it, and a bound on a statement
# (ADR-0075). The deployment step retries a failed migration; a revision whose operation
# needs longer sets its own limit with `SET LOCAL`.
MIGRATION_CONNECTION_OPTIONS = (
    f"{UTC_CONNECTION_OPTIONS} -c lock_timeout=5s -c statement_timeout=60s"
)

target_metadata = Base.metadata


def migration_database_url() -> str:
    url = load_settings().migration_database_url
    if url is None:
        raise RuntimeError(
            "APP_MIGRATION_DATABASE_URL is not set: migrations run as the owner role"
        )
    return url.get_secret_value()


def configure_context(**options: object) -> None:
    context.configure(
        target_metadata=target_metadata,
        # `upgrade heads` applies every series; each pending revision commits on its own, so
        # a failure leaves the earlier ones applied and the later ones replayable (ADR-0075).
        transaction_per_migration=True,
        compare_type=True,
        compare_server_default=True,
        **options,  # type: ignore[arg-type]
    )


def run_migrations_offline() -> None:
    """Write the SQL instead of running it (`alembic upgrade heads --sql`), for Squawk."""
    configure_context(
        url=migration_database_url(),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(
        migration_database_url(),
        poolclass=NullPool,
        connect_args={"options": MIGRATION_CONNECTION_OPTIONS},
    )
    with engine.connect() as connection:
        run_with_connection(connection)
    engine.dispose()


def run_with_connection(connection: Connection) -> None:
    configure_context(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
