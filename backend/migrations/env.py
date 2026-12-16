"""Alembic's environment: how a migration reaches the database (ADR-0011, ADR-0075, ADR-0081).

Migrations run as the owner role, from `APP_MIGRATION_DATABASE_URL`; the application role
cannot create a table. The metadata is the one of every model of the application.

A revision never reads the application's settings: this module reads what a revision needs
and hands it over in `config.attributes` (`application_role`), so a later change to the
settings cannot break a revision written before it.
"""

from logging.config import fileConfig

import foundation_auth
from alembic import context
from sqlalchemy import NullPool, create_engine

from app.core.config import load_settings
from app.core.database import UTC_CONNECTION_OPTIONS
from app.db.models import Base

# Every revision gets a short wait for locks, so an `ALTER TABLE` queued behind a long
# transaction fails instead of blocking every query behind it, and a bound on a statement
# (ADR-0075). The deployment step retries a failed migration; a revision whose operation
# needs longer sets its own limit with `SET LOCAL`.
LOCK_TIMEOUT = "5s"
STATEMENT_TIMEOUT = "60s"
MIGRATION_CONNECTION_OPTIONS = (
    f"{UTC_CONNECTION_OPTIONS} -c lock_timeout={LOCK_TIMEOUT} "
    f"-c statement_timeout={STATEMENT_TIMEOUT}"
)

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

settings = load_settings()
# The name of the role the revisions grant rights to (ADR-0081); None when not configured.
config.attributes["application_role"] = settings.database_application_role


# The four tables of Procrastinate's schema (ADR-0053), by name.
QUEUE_TABLES = frozenset(
    {
        "procrastinate_events",
        "procrastinate_jobs",
        "procrastinate_periodic_defers",
        "procrastinate_workers",
    }
)


def tables_of_other_series() -> frozenset[str]:
    """Name the tables that another series owns: the queue's and the authentication package's.

    Read at each call, so the package's list is the one of the installed version.
    """
    return QUEUE_TABLES | foundation_auth.TABLE_NAMES


def include_object(
    obj: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    """Leave the tables of the other series out of the comparison with the models (ADR-0011).

    Autogeneration compares the application's models with the database. The queue's tables
    (ADR-0053) and the authentication package's (ADR-0046) are in the database and in no model
    of the application: without this filter it proposes to drop them, and `alembic check`
    fails. The filter works on both sides of the comparison, whatever `reflected` says: when the
    application loads the package's models so that its foreign keys to the account resolve,
    the tables are in the models too, and excluding only the database side would make
    Alembic propose to create them again, in the application's series. Only a table of that
    name is excluded (its indexes and constraints follow it); a dropped application table is
    still detected.
    """
    if type_ == "table" and name is not None and name in tables_of_other_series():
        return False
    return True


def migration_database_url() -> str:
    url = settings.migration_database_url
    if url is None:
        raise RuntimeError(
            "APP_MIGRATION_DATABASE_URL is not set: migrations run as the owner role"
        )
    return url.get_secret_value()


def run_migrations_offline() -> None:
    """Write the SQL instead of running it (`alembic upgrade heads --sql`), for Squawk.

    It needs a dialect, not a server, so no credential is read. The SQL sets the two timeouts
    first, as every connection of an online run does, so the linter sees what production runs.
    """
    context.configure(
        dialect_name="postgresql",
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        transaction_per_migration=True,
    )
    context.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
    context.execute(f"SET statement_timeout = '{STATEMENT_TIMEOUT}'")
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(
        migration_database_url(),
        poolclass=NullPool,
        connect_args={"options": MIGRATION_CONNECTION_OPTIONS},
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            # `upgrade heads` applies every series; each pending revision commits on its
            # own, so a failure leaves the earlier ones applied and the later ones
            # replayable (ADR-0075).
            transaction_per_migration=True,
            compare_type=True,
            compare_server_default=True,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
