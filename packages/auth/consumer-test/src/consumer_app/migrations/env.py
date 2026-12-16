"""Alembic's environment of the consumer: it migrates with the owner role's URL it is given.

The URL and the application role's name come in `config.attributes`, set by whoever runs the
migrations (the tests, here); a revision never reads any setting of its own.
"""

from alembic import context
from sqlalchemy import NullPool, create_engine

config = context.config


def run_migrations_online() -> None:
    engine = create_engine(config.attributes["owner_url"], poolclass=NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
