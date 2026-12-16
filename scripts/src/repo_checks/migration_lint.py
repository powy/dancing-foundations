"""Lint the SQL of the migrations a change adds, with Squawk (ADR-0075).

Each added or modified revision is written as SQL with `alembic upgrade <from>:<to> --sql`,
which needs no database, and handed to Squawk alone: the tables of earlier revisions are
then existing tables, so an index on one without `CONCURRENTLY` is refused, where in the
SQL of the whole history it would look like an index on a table created a moment before.

A justified exception is written in the revision, as the first line of the statement it
excuses: `op.execute("-- squawk-ignore require-concurrent-index-creation\\nCREATE INDEX ...")`.
"""

import ast
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Every series of ADR-0011: the application's, `backend/migrations/<series>/versions/<revision>.py`,
# and a package's, inside the package: `packages/<name>/src/<module>/migrations/versions/<revision>.py`.
REVISION_FILE = re.compile(
    r"(?:backend/migrations/[^/]+|packages/[^/]+/src/[^/]+/migrations)/versions/[^/]+\.py"
)
# Alembic's own bookkeeping table, written before the first revision: not the project's SQL.
VERSION_TABLE = re.compile(r"CREATE TABLE alembic_version \(.*?\);\n", re.DOTALL)


NOT_A_LITERAL = object()


@dataclass(frozen=True)
class Revision:
    identifier: str
    parents: tuple[str, ...]


def revision_files(changed_paths: list[str]) -> list[str]:
    """Return the revision files among the changed paths, in a stable order."""
    return sorted(path for path in changed_paths if REVISION_FILE.fullmatch(path))


def parse_revision(source: str) -> Revision:
    """Read `revision` and `down_revision` from a revision's source, without running it."""
    values: dict[str, object] = {}
    for node in ast.parse(source).body:
        match node:
            case ast.AnnAssign(target=ast.Name(id=name), value=ast.expr() as value):
                values[name] = _literal(value)
            case ast.Assign(targets=[ast.Name(id=name)], value=value):
                values[name] = _literal(value)
            case _:
                pass
    identifier = values.get("revision")
    if not isinstance(identifier, str):
        raise ValueError("the revision has no `revision` identifier")
    return Revision(identifier, _parents(values.get("down_revision")))


def _literal(node: ast.expr) -> object:
    try:
        return ast.literal_eval(node)
    except ValueError:
        # Not a literal: unknown, never read as "no parent", which would lint the whole history.
        return NOT_A_LITERAL


def _parents(down_revision: object) -> tuple[str, ...]:
    match down_revision:
        case _ if down_revision is NOT_A_LITERAL:
            raise ValueError("`down_revision` is not a literal: write the identifier itself")
        case None:
            return ()
        case str():
            return (down_revision,)
        case tuple() | list():
            return tuple(str(parent) for parent in down_revision)
        case _:
            raise ValueError("`down_revision` is neither an identifier, a list nor None")


def alembic_range(revision: Revision) -> str | None:
    """Return the range whose SQL is this revision's, or None for a merge: it has no SQL."""
    match revision.parents:
        case ():
            return f"base:{revision.identifier}"
        case (parent,):
            return f"{parent}:{revision.identifier}"
        case _:
            return None


def merge_has_operations(source: str) -> bool:
    """Tell whether the `upgrade()` of a merge does anything: it should only join two heads."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and node.name == "upgrade":
            return any(
                not (
                    isinstance(statement, ast.Pass)
                    or (
                        isinstance(statement, ast.Expr)
                        and isinstance(statement.value, ast.Constant)
                    )
                )
                for statement in node.body
            )
    return False


def runs_frozen_sql(source: str) -> bool:
    """Tell whether a revision runs a library's SQL file, frozen unchanged (ADR-0053).

    Such a revision declares `FROZEN_SQL = "<file>"`. The SQL is the library's, not the
    project's to rewrite: it is out of the scope of the check, which is not an exception
    that would need an expiry date (ADR-0078).
    """
    return any(
        isinstance(node, ast.Assign | ast.AnnAssign)
        and any(
            isinstance(target, ast.Name) and target.id == "FROZEN_SQL"
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        )
        for node in ast.parse(source).body
    )


def without_bookkeeping(sql: str) -> str:
    """Remove Alembic's own table, which every history starts with, from the SQL."""
    return VERSION_TABLE.sub("", sql)


def squawk_command(squawk_configuration: Path, file_name: str) -> list[str]:
    """Return the command that reads the SQL on its standard input, reported under `file_name`."""
    return ["squawk", "--config", str(squawk_configuration), "--stdin-filepath", file_name]


def sql_of(revision_range: str, backend: Path) -> str:
    completed = subprocess.run(  # noqa: S603
        ["uv", "run", "--locked", "--directory", str(backend), "alembic", "upgrade"]  # noqa: S607
        + [revision_range, "--sql"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"alembic could not write {revision_range} as SQL:\n{completed.stderr}")
    return completed.stdout


def squawk_passes(sql: str, squawk_configuration: Path, file_name: str) -> bool:
    completed = subprocess.run(  # noqa: S603
        squawk_command(squawk_configuration, file_name),
        input=sql,
        capture_output=True,
        text=True,
        check=False,
    )
    sys.stdout.write(completed.stdout)
    sys.stderr.write(completed.stderr)
    return completed.returncode == 0


def changed_revision_files(base: str, repository: Path) -> list[str]:
    """List the revision files a change adds or modifies since `base` (a commit)."""
    completed = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "git",
            "diff",
            "--no-renames",
            "--name-only",
            "--diff-filter=AM",
            "-z",
            "--merge-base",
            base,
        ],
        cwd=repository,
        capture_output=True,
        text=True,
        check=True,
    )
    return revision_files([path for path in completed.stdout.split("\0") if path])


def main(arguments: list[str]) -> int:
    """Lint the revisions changed since the commit named in `arguments`; return the exit code."""
    if len(arguments) != 1:
        sys.stderr.write("usage: python -m repo_checks.migration_lint <base commit>\n")
        return 2
    repository = Path.cwd()
    files = changed_revision_files(arguments[0], repository)
    if not files:
        sys.stdout.write("migration lint: no revision added or modified.\n")
        return 0
    all_pass = True
    for file in files:
        source = (repository / file).read_text(encoding="utf-8")
        if runs_frozen_sql(source):
            sys.stdout.write(f"{file}: runs a library's frozen SQL file, out of scope.\n")
            continue
        revision = parse_revision(source)
        revision_range = alembic_range(revision)
        if revision_range is None:
            # A merge writes no SQL of its own range: it is accepted only when it does nothing.
            if merge_has_operations(source):
                sys.stdout.write(
                    f"{file}: a merge that changes the schema; put that in its own revision.\n"
                )
                all_pass = False
            else:
                sys.stdout.write(f"{file}: a merge of heads, no SQL to lint.\n")
            continue
        sql = without_bookkeeping(sql_of(revision_range, repository / "backend"))
        passed = squawk_passes(sql, repository / ".squawk.toml", file)
        sys.stdout.write(f"{file}: {'ok' if passed else 'refused by Squawk'}\n")
        all_pass = all_pass and passed
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
