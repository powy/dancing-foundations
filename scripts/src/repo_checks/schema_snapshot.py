"""The schema snapshot, `contract/schema.sql` (ADR-0121, CTR-R17, CTR-R18).

`generate` migrates a throwaway database of the test server with the reference backend, as the
owner role, dumps it with the `pg_dump` of the server's own container (so the version is the
pinned PostgreSQL's), normalizes the dump and writes the file. `check` produces the snapshot
twice, fails when the two differ, and fails when the committed file differs from them.

The normalization is pure: statements are the objects of the dump, sorted; comments, owner
statements and session settings are removed; so are the objects private to the backend, named in
`contract/schema-exclusions/<backend>.txt`. Nothing else may be excluded: the file is read in
review, and `exclusion_problems` refuses a name that is neither the migration tool's bookkeeping
nor the job engine's. What depends on the backend is in a `BackendSchema`; `schema_comparison`
uses the same steps on another backend's migrations.
"""

import re
import secrets
import subprocess
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

SNAPSHOT = Path("contract/schema.sql")
ENV_EXAMPLE = Path(".env.example")
# Migrations, a dump and a copy of an empty database take seconds; a hung tool must fail.
TIMEOUT_SECONDS = 180

# What `pg_dump` writes before each object, and after the last one.
OBJECT_HEADER = re.compile(
    r"^--\n-- Name: (?P<name>.*?); Type: (?P<type>.*?); Schema: .*?; Owner: .*\n--\n\n",
    re.MULTILINE,
)
DUMP_END = re.compile(r"^--\n-- PostgreSQL database dump complete\n--\n", re.MULTILINE)
OWNER_STATEMENT = re.compile(r"^ALTER .* OWNER TO .*;\n", re.MULTILINE)
# `pg_dump` 18 guards `psql` with a random token that changes at every run.
RESTRICT_LINE = re.compile(r"^\\(?:un)?restrict .*\n", re.MULTILINE)
# `pg_dump` sets these once, before its first table: they end the text of whichever object comes
# just above, which depends on the names of a backend's private objects. Only the end is read: a
# function's body may hold such a line.
TRAILING_SETTINGS = re.compile(r"(?:\n+SET \w+ = .*;)+\n*\Z")
MIGRATION_URL_VARIABLE = "APP_MIGRATION_DATABASE_URL"


@dataclass(frozen=True)
class BackendSchema:
    """How a backend migrates a database, and which objects it may keep out of the contract.

    The two commands run from the root of the repository, on the database that `POSTGRES_PORT`,
    `POSTGRES_DB` and `APP_MIGRATION_DATABASE_URL` name. They call the migration tool itself, never
    a `mise` task: `mise` would set these variables again, to the development database. The URL has
    the form SQLAlchemy reads (`postgresql+psycopg://`): a tool that refuses it converts it itself.
    """

    exclusions: Path
    # The two kinds of object an exclusion file may name (CTR-R18): these tables, and what has
    # the job engine's word in its name. The PostgreSQL schema of an object is not read: an engine
    # that keeps plain names (`job`) in a schema of its own needs qualified exclusions first.
    bookkeeping_tables: tuple[str, ...]
    job_engine_word: str
    # Apply every migration of every series; undo them all.
    upgrade: tuple[str, ...]
    downgrade: tuple[str, ...]


ALEMBIC = ("uv", "run", "--locked", "--directory", "backend", "alembic")
FASTAPI = BackendSchema(
    exclusions=Path("contract/schema-exclusions/fastapi.txt"),
    bookkeeping_tables=("alembic_version",),
    job_engine_word="procrastinate",
    upgrade=(*ALEMBIC, "upgrade", "heads"),
    downgrade=(*ALEMBIC, "downgrade", "base"),
)


class RefusedExclusionsError(ValueError):
    """An exclusion file that names the wrong objects, or misses some."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = tuple(problems)


@dataclass(frozen=True)
class DumpedObject:
    name: str
    statements: str


def parse_exclusions(text: str) -> tuple[str, ...]:
    """Read the names of an exclusion file: one per line, `#` lines and blank lines ignored."""
    lines = (line.strip() for line in text.splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


def exclusion_problems(names: tuple[str, ...], backend: BackendSchema) -> list[str]:
    """Name each entry that is not the migration tool's bookkeeping or the job engine's, and
    each duplicate or misplaced entry (the file is sorted, so a review reads it at a glance)."""
    problems = [
        f"{name}: neither a bookkeeping table of the migrations nor an object of the job engine"
        for name in names
        if name not in backend.bookkeeping_tables and backend.job_engine_word not in name
    ]
    if len(set(names)) != len(names):
        problems.append("a name is listed twice")
    if list(names) != sorted(names):
        problems.append("the names are not sorted")
    return problems


def split_objects(dump: str) -> list[DumpedObject]:
    """Cut a dump into its objects, each with the header's name; text before the first goes."""
    body = DUMP_END.split(dump)[0]
    pieces = OBJECT_HEADER.split(body)
    # `split` with two groups gives: text before, then (name, type, text) for each object.
    return [
        DumpedObject(name=pieces[index], statements=pieces[index + 2])
        for index in range(1, len(pieces), 3)
    ]


def header_names(name: str) -> tuple[str, ...]:
    """The identifiers a header names: `table constraint`, `TABLE table`, `function(args)`."""
    without_arguments = name.split("(", 1)[0]
    return tuple(without_arguments.split())


def is_private(dumped: DumpedObject, excluded: frozenset[str]) -> bool:
    return any(identifier in excluded for identifier in header_names(dumped.name))


def clean_statements(statements: str) -> str:
    without_owner = OWNER_STATEMENT.sub("", RESTRICT_LINE.sub("", statements))
    return TRAILING_SETTINGS.sub("", without_owner).strip("\n")


def normalize(dump: str, excluded: frozenset[str]) -> str:
    """Return the snapshot of a dump: the public objects' statements, cleaned and sorted."""
    kept = [
        clean_statements(dumped.statements)
        for dumped in split_objects(dump)
        if not is_private(dumped, excluded)
    ]
    return "\n\n".join(sorted(statements for statements in kept if statements)) + "\n"


def unused_exclusions(dump: str, excluded: frozenset[str]) -> list[str]:
    """Name each excluded name that no object of the dump carries: the list must stay exact."""
    named = {
        identifier for dumped in split_objects(dump) for identifier in header_names(dumped.name)
    }
    return sorted(excluded - named)


def leaked_private_objects(snapshot: str, backend: BackendSchema) -> list[str]:
    """Name what a snapshot still holds of the bookkeeping or the job engine: a missing entry."""
    private_words = (*backend.bookkeeping_tables, backend.job_engine_word)
    return [word for word in private_words if word in snapshot.lower()]


def snapshot_from_dump(dump: str, exclusions_text: str, backend: BackendSchema) -> str:
    """Normalize a dump with an exclusion file; refuse an entry that is wrong or unused."""
    names = parse_exclusions(exclusions_text)
    problems = exclusion_problems(names, backend)
    excluded = frozenset(names)
    problems += [
        f"{name}: names no object of the database" for name in unused_exclusions(dump, excluded)
    ]
    snapshot = normalize(dump, excluded)
    problems += [
        f"the snapshot still holds objects of '{word}': list them in the exclusion file"
        for word in leaked_private_objects(snapshot, backend)
    ]
    if problems:
        raise RefusedExclusionsError(problems)
    return snapshot


def read_environment_defaults(text: str) -> dict[str, str]:
    """The `KEY=value` lines of `.env.example`: the values the services are created with."""
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key.strip(): value.strip() for key, value in pairs if not key.lstrip().startswith("#")}


@dataclass(frozen=True)
class DatabaseServer:
    """What the commands need to reach the test server."""

    port: str
    template_database: str
    superuser: str
    owner: str
    owner_password: str


def owner_url(server: DatabaseServer, database: str) -> str:
    """The URL the migrations connect with: the owner role, on the test server."""
    user = quote(server.owner, safe="")
    password = quote(server.owner_password, safe="")
    return (
        f"postgresql+psycopg://{user}:{password}@127.0.0.1:{server.port}/{quote(database, safe='')}"
    )


def database_server_from(values: Mapping[str, str]) -> DatabaseServer:
    return DatabaseServer(
        port=values["POSTGRES_TEST_PORT"],
        template_database=values["POSTGRES_TEST_DB"],
        superuser=values["POSTGRES_SUPERUSER"],
        owner=values["DB_OWNER_USER"],
        owner_password=values["DB_OWNER_PASSWORD"],
    )


def _run(command: list[str], root: Path, environment: Mapping[str, str] | None = None) -> str:
    done = subprocess.run(  # noqa: S603
        command,
        cwd=root,
        env=None if environment is None else dict(environment),
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command[:4])} failed:\n{done.stderr}")
    return done.stdout


def _psql(server: DatabaseServer, root: Path, statement: str) -> None:
    _run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "postgres-test",
            "psql",
            "-U",
            server.superuser,
            "-d",
            "postgres",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            statement,
        ],  # fmt: skip
        root,
    )


@contextmanager
def throwaway_database(
    root: Path, server: DatabaseServer, environment: Mapping[str, str]
) -> Iterator[dict[str, str]]:
    """Copy the empty test database; give the environment that names the copy to a migration tool.

    The test server's empty database carries the roles' rights on the schema (ADR-0081). The copy
    is dropped whatever happens.
    """
    name = f"snapshot_{secrets.token_hex(4)}"
    _psql(
        server,
        root,
        f'CREATE DATABASE "{name}" TEMPLATE "{server.template_database}" OWNER "{server.owner}"',
    )
    try:
        # Under `mise run` the migration URL is already set, to the development database; outside
        # it, `mise.toml` builds it from these two variables. Both are set, so either way the
        # migration reaches the copy and never the development database.
        yield {
            **environment,
            "POSTGRES_PORT": server.port,
            "POSTGRES_DB": name,
            MIGRATION_URL_VARIABLE: owner_url(server, name),
        }
    finally:
        _psql(server, root, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def run_migrations(
    root: Path, command: tuple[str, ...], migration_environment: Mapping[str, str]
) -> None:
    """Run a backend's migration command on the database `migration_environment` names."""
    _run(list(command), root, migration_environment)


def schema_dump(root: Path, server: DatabaseServer, database: str) -> str:
    """Dump the schema of a database of the test server, with the server's own `pg_dump`."""
    return _run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "postgres-test",
            "pg_dump",
            "-U",
            server.superuser,
            "--schema-only",
            database,
        ],  # fmt: skip
        root,
    )


def local_test_server(root: Path, environment: Mapping[str, str]) -> DatabaseServer:
    """The test server of this checkout: `.env.example`'s values, unless the environment has others."""
    defaults = read_environment_defaults((root / ENV_EXAMPLE).read_text(encoding="utf-8"))
    return database_server_from({**defaults, **environment})


def produce(root: Path, environment: Mapping[str, str]) -> str:
    """Return the snapshot the reference backend's migrations produce."""
    server = local_test_server(root, environment)
    with throwaway_database(root, server, environment) as migration_environment:
        run_migrations(root, FASTAPI.upgrade, migration_environment)
        dump = schema_dump(root, server, migration_environment["POSTGRES_DB"])
    exclusions_text = (root / FASTAPI.exclusions).read_text(encoding="utf-8")
    return snapshot_from_dump(dump, exclusions_text, FASTAPI)


def check(root: Path, environment: Mapping[str, str]) -> list[str]:
    """Name what is wrong with the committed snapshot: stale, or not reproducible."""
    first = produce(root, environment)
    if produce(root, environment) != first:
        return [f"{SNAPSHOT}: two runs of the generation give different bytes"]
    path = root / SNAPSHOT
    if not path.is_file():
        return [f"missing: {SNAPSHOT}"]
    if path.read_text(encoding="utf-8") != first:
        return [f"changed: {SNAPSHOT}"]
    return []


def main(arguments: list[str], environment: Mapping[str, str]) -> int:
    root = Path.cwd()
    if arguments == ["generate"]:
        (root / SNAPSHOT).write_text(produce(root, environment), encoding="utf-8")
        return 0
    if arguments == ["check"]:
        problems = check(root, environment)
        for problem in problems:
            sys.stderr.write(f"{problem}\n")
        if problems:
            sys.stderr.write("The schema snapshot is stale: run `mise run generate:schema`.\n")
            return 1
        return 0
    sys.stderr.write("usage: python -m repo_checks.schema_snapshot generate|check\n")
    return 2


if __name__ == "__main__":
    import os

    # The one read of the process environment: the services' names and ports, set by `mise`.
    sys.exit(main(sys.argv[1:], os.environ))  # noqa: TID251
