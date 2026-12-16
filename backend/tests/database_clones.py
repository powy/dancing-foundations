"""Creating and dropping the test databases, and the templates they are cloned from (ADR-0031).

The chain is: the server's own test database (`app_test`, empty), a migrated template cached
on a hash of the migrations, one template per xdist worker cloned from it, and one database
per test cloned from the worker's. PostgreSQL refuses to clone a database anyone else is
connected to, and it locks the source while it copies, so two workers never clone the same
template at once (the advisory lock) and every clone first ends the sessions left on its
source.

The role used here may create and drop any database on the server, so everything is refused
before it runs unless it is the test server's own, and a database may only be dropped when
this helper created it.
"""

import hashlib
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import coerce_resource_to_filename
from database_server import ClonedDatabase, TestServer, render_url
from psycopg import sql

from app.core.identifiers import new_random_identifier

CloneStrategy = Literal["WAL_LOG", "FILE_COPY"]

# Written on every database the helper creates, and checked before it drops one: a database
# without it was made by someone else, whatever its name looks like.
CREATED_BY_THE_HELPER = "created by the test database helper"

# The names the helper gives. A name outside this shape is neither created nor dropped.
OWN_NAME = re.compile(r"^test_(clone|worker|template|building)_[a-z0-9_]{1,40}$")
WORKER_ID = re.compile(r"^[a-z0-9]{1,12}$")

# Held while a shared template is built or cloned: `pg_advisory_lock` takes a number.
CLONE_LOCK_KEY = 3_105_031
DROP_ATTEMPTS = 10
DROP_PAUSE_SECONDS = 0.2
CONNECT_TIMEOUT_SECONDS = 5

DEFAULT_STRATEGY: CloneStrategy = "WAL_LOG"


class DatabaseRefusedError(Exception):
    """The helper was asked to touch a server or a database that is not its own."""


def refusal_for_server(server: TestServer) -> str | None:
    """Say why this is not the test server, from its configuration alone."""
    if server.postgres_test_port == server.postgres_port:
        return "the test server's port is the development server's: refusing to touch it"
    if server.postgres_test_db == server.postgres_db:
        return "the test server's database is the development database: refusing to touch it"
    return None


def refusal_for_live_server(*, fsync: str, is_superuser: str) -> str | None:
    """Say why a server that answered is not the test server.

    The test server runs with durability off (ADR-0032) and gives its administrator no more
    than the right to create databases; a durable server, or a superuser, is someone else's.
    """
    if fsync != "off":
        return "the server keeps its data safe (fsync is on): it is not the test server"
    if is_superuser != "off":
        return "the administrator role is a superuser: it is not the test server's role"
    return None


def refusal_for_name(name: str) -> str | None:
    """Say why the helper may not create or drop a database of this name."""
    if OWN_NAME.fullmatch(name) is None:
        return f"{name!r} is not a name the test database helper gives"
    return None


def require_own_name(name: str) -> None:
    refusal = refusal_for_name(name)
    if refusal is not None:
        raise DatabaseRefusedError(refusal)


@contextmanager
def administrator(server: TestServer) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """Connect as the test-only administrator, once the server is known to be the test server."""
    refusal = refusal_for_server(server)
    if refusal is not None:
        raise DatabaseRefusedError(refusal)
    # The `postgres` database, never a template: nobody else is connected to those.
    with psycopg.connect(
        host="127.0.0.1",
        port=server.postgres_test_port,
        user=server.db_test_admin_user,
        password=server.db_test_admin_password,
        dbname="postgres",
        autocommit=True,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
    ) as connection:
        fsync = connection.execute("SHOW fsync").fetchone()
        is_superuser = connection.execute("SHOW is_superuser").fetchone()
        refusal = refusal_for_live_server(
            fsync=str(fsync[0] if fsync else ""),
            is_superuser=str(is_superuser[0] if is_superuser else ""),
        )
        if refusal is not None:
            raise DatabaseRefusedError(refusal)
        yield connection


@contextmanager
def one_clone_at_a_time(
    connection: psycopg.Connection[tuple[object, ...]], source: str
) -> Iterator[None]:
    """Hold the lock of a source: its clones go one after the other, other sources' do not."""
    key = [CLONE_LOCK_KEY, source]
    connection.execute("SELECT pg_advisory_lock(%s, hashtext(%s))", key)
    try:
        yield
    finally:
        connection.execute("SELECT pg_advisory_unlock(%s, hashtext(%s))", key)


def end_sessions_on(connection: psycopg.Connection[tuple[object, ...]], database: str) -> None:
    """End every session on a database but this one: a clone is refused while any is open.

    Disposing a pool is not enough, and a cancelled query can strand a connection elsewhere
    (ADR-0031). The administrator may end the owner role's sessions, not the application
    role's: that one fails here, at once, with PostgreSQL's own message.
    """
    connection.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = %s AND pid <> pg_backend_pid() AND backend_type = 'client backend' "
        "AND usesysid NOT IN (SELECT oid FROM pg_roles WHERE rolsuper)",
        [database],
    )


def clone_database(
    connection: psycopg.Connection[tuple[object, ...]],
    server: TestServer,
    source: str,
    name: str,
    strategy: CloneStrategy = DEFAULT_STRATEGY,
) -> ClonedDatabase:
    """Copy `source` into a new database owned by the owner role, as production's is.

    It never retries: a failed clone fails the test at once with PostgreSQL's error.
    """
    require_own_name(name)
    if source != server.postgres_test_db:
        require_own_name(source)
    with one_clone_at_a_time(connection, source):
        end_sessions_on(connection, source)
        connection.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {} OWNER {} STRATEGY {}").format(
                sql.Identifier(name),
                sql.Identifier(source),
                sql.Identifier(server.db_owner_user),
                sql.SQL(strategy),
            )
        )
    try:
        # The rights on the database itself, and its comment, are not copied from the source.
        connection.execute(
            sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                sql.Identifier(name), sql.Literal(CREATED_BY_THE_HELPER)
            )
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name))
        )
        connection.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(
                sql.Identifier(name),
                sql.Identifier(server.db_owner_user),
                sql.Identifier(server.db_app_user),
            )
        )
    except BaseException:
        # Just created by this call, so this is the one drop that needs no comment.
        connection.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )
        raise
    return ClonedDatabase(
        name=name,
        owner_url=render_url(server, server.db_owner_user, server.db_owner_password, name),
        application_url=render_url(server, server.db_app_user, server.db_app_password, name),
    )


def drop_database(connection: psycopg.Connection[tuple[object, ...]], name: str) -> None:
    """Drop a database this helper created, waiting for the sessions a test just closed to end.

    `FORCE` ends them, but the administrator may only end the owner role's sessions, not the
    application role's, so the drop is tried again a few times instead.
    """
    require_own_name(name)
    row = connection.execute(
        "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s", [name]
    ).fetchone()
    if row is None:
        return
    if row[0] != CREATED_BY_THE_HELPER:
        raise DatabaseRefusedError(f"{name!r} exists and the helper did not create it")
    statement = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
    for _ in range(DROP_ATTEMPTS - 1):
        try:
            connection.execute(statement)
        except psycopg.errors.InsufficientPrivilege, psycopg.errors.ObjectInUse:
            time.sleep(DROP_PAUSE_SECONDS)
        else:
            return
    connection.execute(statement)


def database_exists(connection: psycopg.Connection[tuple[object, ...]], name: str) -> bool:
    row = connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone()
    return row is not None


def migrations_hash(configuration: Config) -> str:
    """A hash of every series of migrations and of the environment that runs them.

    Any change to either changes what the migrated template holds, so any change gives
    another template.
    """
    script = ScriptDirectory.from_config(configuration)
    digest = hashlib.sha256()
    files = [Path(script.dir) / "env.py"]
    # A location is a folder or a resource of an installed package (`package:path`).
    for location in sorted(
        coerce_resource_to_filename(location) for location in script.version_locations
    ):
        files.extend(
            sorted(
                path
                for path in location.rglob("*")
                if path.is_file() and "__pycache__" not in path.parts
            )
        )
    for file in files:
        digest.update(file.name.encode())
        digest.update(b"\0")
        digest.update(file.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


@dataclass(frozen=True)
class MigratedTemplate:
    name: str
    built: bool


def ensure_migrated_template(
    connection: psycopg.Connection[tuple[object, ...]],
    server: TestServer,
    configuration: Config,
) -> MigratedTemplate:
    """Return the template migrated to every head, building it when the migrations changed.

    It is built under another name and renamed when complete, so a run that dies half-way
    leaves no template that looks finished. Older templates are left: a second checkout may
    still use one, and the server forgets them when it stops (ADR-0032).
    """
    name = f"test_template_{migrations_hash(configuration)[:16]}"
    with one_clone_at_a_time(connection, name):
        if database_exists(connection, name):
            return MigratedTemplate(name=name, built=False)
        building = clone_database(
            connection,
            server,
            server.postgres_test_db,
            f"test_building_{new_random_identifier().hex[:16]}",
        )
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setenv("APP_MIGRATION_DATABASE_URL", building.owner_url)
                patch.setenv("APP_DATABASE_APPLICATION_ROLE", server.db_app_user)
                command.upgrade(configuration, "heads")
            end_sessions_on(connection, building.name)
            connection.execute(
                sql.SQL("ALTER DATABASE {} RENAME TO {}").format(
                    sql.Identifier(building.name), sql.Identifier(name)
                )
            )
        except BaseException:
            drop_database(connection, building.name)
            raise
    return MigratedTemplate(name=name, built=True)


class WorkerTemplates:
    """The two templates of one xdist worker, built when first asked for and dropped at close.

    Cloned from the shared ones, so the worker's tests never touch a database another
    worker's tests use.
    """

    def __init__(self, server: TestServer, worker_id: str, configuration: Config) -> None:
        if WORKER_ID.fullmatch(worker_id) is None:
            raise DatabaseRefusedError(f"{worker_id!r} is not a worker name")
        self._server = server
        self._worker_id = worker_id
        self._configuration = configuration
        self._names: dict[str, str] = {}

    def empty_template(self) -> str:
        """The worker's copy of the server's empty test database."""
        return self._names.get("empty") or self._build("empty", self._server.postgres_test_db)

    def migrated_template(self) -> str:
        """The worker's copy of the migrated template."""
        existing = self._names.get("migrated")
        if existing:
            return existing
        with administrator(self._server) as connection:
            shared = ensure_migrated_template(connection, self._server, self._configuration)
        return self._build("migrated", shared.name)

    def _build(self, kind: str, source: str) -> str:
        name = f"test_worker_{kind}_{self._worker_id}_{new_random_identifier().hex[:8]}"
        with administrator(self._server) as connection:
            clone_database(connection, self._server, source, name)
        self._names[kind] = name
        return name

    def close(self) -> None:
        with administrator(self._server) as connection:
            names, self._names = list(self._names.values()), {}
            for name in names:
                # Each one is tried: a failure on the first leaves the second behind otherwise.
                with suppress(psycopg.Error):
                    drop_database(connection, name)


@contextmanager
def cloned_from(server: TestServer, source: str) -> Iterator[tuple[ClonedDatabase, float]]:
    """Give a test its own database, copied from `source`, and drop it afterwards.

    Also gives the seconds the copy took, which the run reports (ADR-0031).
    """
    name = f"test_clone_{new_random_identifier().hex}"
    with administrator(server) as connection:
        started = time.perf_counter()
        database = clone_database(connection, server, source, name)
        elapsed = time.perf_counter() - started
        try:
            yield database, elapsed
        finally:
            drop_database(connection, name)
