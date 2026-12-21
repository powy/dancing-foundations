"""The checks that run before the API takes traffic: which database this is, and its schema (ADR-0080).

The decisions are pure functions (`decide_start`); the reads of the code's migrations and of
the database are separate, so the worker reuses all of it (Stage 1). Nothing runs at import.
"""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.schema_check import (
    AheadOfCode,
    BehindCode,
    CodeSeries,
    SchemaState,
    compare_series,
    strictest,
)

logger = logging.getLogger(__name__)

# The name this project writes in the identity table (the first migration holds the same
# one). A project derived from this foundation changes both before its first deployment.
PROJECT_NAME = "snacky"

# The project is being renamed to dancing-foundations in two pull requests, since the code on
# `main` must run on the schema of the next one (ADR-0075). This one accepts the name the next
# one writes in the first migration; the next one sets `PROJECT_NAME` to it and removes this.
NAMES_ALSO_ACCEPTED: frozenset[str] = frozenset({"dancing"})

# `alembic.ini` sits at the root of `backend/`, two folders above `src/app/core`'s package.
DEFAULT_ALEMBIC_CONFIG = Path(__file__).resolve().parents[3] / "alembic.ini"


# A database that silently drops packets must end in a refusal, not a hung start.
READ_TIMEOUT_SECONDS = 30


class StartupRefusedError(Exception):
    """The process must not take traffic; the message says why and what to do."""


@dataclass(frozen=True)
class DatabaseState:
    """What the start-up check reads from the database."""

    revisions: frozenset[str]
    identity: str | None


@dataclass(frozen=True)
class Refuse:
    reason: str


@dataclass(frozen=True)
class StartWithWarning:
    reason: str


@dataclass(frozen=True)
class Start:
    pass


StartDecision = Refuse | StartWithWarning | Start


def decide_start(
    series: tuple[CodeSeries, ...],
    state: DatabaseState,
    expected_identity: str,
    also_accepted: frozenset[str] = frozenset(),
) -> StartDecision:
    """Decide from plain values whether the process may start (ADR-0080, table of states).

    The identity comes first: another project's database also looks ahead of the code, and
    must be refused, not started with a warning. `also_accepted` holds the other names this
    project's database may carry while the project is renamed.
    """
    if state.identity is None:
        return Refuse(
            "the database holds no project identity: it is not this project's database, "
            "or it was never migrated (run `mise run migrate`)"
        )
    if state.identity != expected_identity and state.identity not in also_accepted:
        return Refuse(
            f"the database belongs to the project {state.identity!r}, not {expected_identity!r}: "
            "check APP_DATABASE_URL"
        )
    return _decision_for(strictest(compare_series(series, state.revisions)))


def _decision_for(schema: SchemaState) -> StartDecision:
    match schema:
        case BehindCode(series=label, database_revision=found, code_head=head):
            return Refuse(
                f"the database is behind the code for the series {label!r} "
                f"(at {found or 'no revision'}, the code expects {head}): run `mise run migrate`"
            )
        case AheadOfCode(series=label, unknown_revisions=unknown):
            names = ", ".join(sorted(unknown))
            return StartWithWarning(
                f"the database is ahead of the code for the series {label!r}: "
                f"unknown revision {names}"
            )
        case None:
            return Start()
        case unreachable:
            assert_never(unreachable)


def load_code_series(alembic_config_path: Path = DEFAULT_ALEMBIC_CONFIG) -> tuple[CodeSeries, ...]:
    """Read the series the code ships, from its migration files (no database)."""
    scripts = ScriptDirectory.from_config(Config(str(alembic_config_path)))
    labels = sorted(
        {label for revision in scripts.walk_revisions() for label in revision.branch_labels}
    )
    return tuple(_series(scripts, label) for label in labels)


def _series(scripts: ScriptDirectory, label: str) -> CodeSeries:
    revisions = frozenset(
        revision.revision
        for revision in scripts.revision_map.iterate_revisions(f"{label}@head", f"{label}@base")
    )
    (head,) = scripts.get_revisions(f"{label}@head")
    return CodeSeries(label=label, revisions=revisions, head=head.revision)


async def read_database_state(engine: AsyncEngine) -> DatabaseState:
    """Read the recorded revisions and the project's name, as the application role.

    A table that does not exist reads as nothing recorded: a database never migrated is
    refused by the decision, with a message that says what to do, not by a SQL error.
    """
    async with engine.connect() as connection:
        revisions = await _read_names(connection, "alembic_version", "version_num")
        identities = await _read_names(connection, "project_identity", "name")
    return DatabaseState(revisions=frozenset(revisions), identity=next(iter(identities), None))


async def _read_names(connection: AsyncConnection, table: str, column: str) -> list[str]:
    exists = await connection.execute(
        text("SELECT to_regclass(:table) IS NOT NULL"), {"table": table}
    )
    if not exists.scalar_one():
        return []
    # `table` and `column` are constants of this module, never a request's value.
    rows = await connection.execute(text(f"SELECT {column} FROM {table}"))  # noqa: S608
    return [str(value) for value in rows.scalars()]


async def run_startup_checks(
    engine: AsyncEngine,
    expected_identity: str = PROJECT_NAME,
    alembic_config_path: Path = DEFAULT_ALEMBIC_CONFIG,
    also_accepted: frozenset[str] = NAMES_ALSO_ACCEPTED,
) -> None:
    """Refuse to start (raise) on a wrong or late database; warn when it is ahead."""
    try:
        async with asyncio.timeout(READ_TIMEOUT_SECONDS):
            state = await read_database_state(engine)
    except TimeoutError as error:
        raise StartupRefusedError(
            f"the database did not answer within {READ_TIMEOUT_SECONDS} s: check APP_DATABASE_URL"
        ) from error
    # Alembic reads and imports the migration files: synchronous work, off the event loop.
    series = await asyncio.to_thread(load_code_series, alembic_config_path)
    decision = decide_start(series, state, expected_identity, also_accepted)
    match decision:
        case Refuse(reason=reason):
            raise StartupRefusedError(reason)
        case StartWithWarning(reason=reason):
            logger.warning("%s", reason)
        case Start():
            pass
