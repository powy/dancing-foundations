"""The comparison of a backend's migrated schema with the contract schema (ADR-0121, rule 6).

`python -m repo_checks.schema_comparison nest` migrates a throwaway database of the test server with
that backend's own migrations, as the owner role, and requires three things (CTR-R35):

- the schema is `contract/schema.sql`, once the objects of the backend's exclusion file are left out;
- the migrations undone give back the schema of the empty database (ADR-0075, rule 7);
- the migrations applied again give the contract schema again.

The tables the backend declares in its gap file are left out of both schemas, until their end date
(CTR-R36). The dump, its normalization and the rules of the exclusion file are those of `schema_snapshot`.
"""

import sys
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path

from repo_checks.conformance_gaps import RefusedGapsError, declared_gaps
from repo_checks.schema_snapshot import (
    FASTAPI,
    SNAPSHOT,
    BackendSchema,
    RefusedExclusionsError,
    local_test_server,
    normalize,
    parse_exclusions,
    run_migrations,
    schema_dump,
    snapshot_from_dump,
    throwaway_database,
)
from repo_checks.schema_tables import without_tables
from repo_checks.text_difference import shown_difference

# A backend is added here with its exclusion file. FastAPI is the reference, which writes the
# contract schema: `check:schema` covers it in CI, and its entry serves to try the comparison.
BACKENDS: Mapping[str, BackendSchema] = {"fastapi": FASTAPI}


def difference_from_contract(
    contract_schema: str,
    dump: str,
    exclusions_text: str,
    backend: BackendSchema,
    declared_tables: frozenset[str] = frozenset(),
) -> list[str]:
    """Return what makes the dump of a migrated database differ from the contract schema."""
    try:
        snapshot = snapshot_from_dump(dump, exclusions_text, backend)
    except RefusedExclusionsError as refusal:
        return [f"in {backend.exclusions}:", *refusal.problems]
    expected, actual = (
        without_tables(schema, declared_tables) for schema in (contract_schema, snapshot)
    )
    if actual == expected:
        return []
    return [shown_difference(str(SNAPSHOT), expected, "the migrated database", actual)]


def difference_from_empty(empty_dump: str, undone_dump: str, exclusions_text: str) -> list[str]:
    """Return what the undone migrations left or removed; the private objects may stay."""
    excluded = frozenset(parse_exclusions(exclusions_text))
    empty, undone = normalize(empty_dump, excluded), normalize(undone_dump, excluded)
    if undone == empty:
        return []
    return [shown_difference("the empty database", empty, "the migrations undone", undone)]


def comparison_problems(
    root: Path,
    backend: BackendSchema,
    environment: Mapping[str, str],
    declared_tables: frozenset[str] = frozenset(),
) -> list[str]:
    """Return why this backend's migrations do not build the contract schema; empty when they do.

    It stops at the first step that fails: after it, the next ones say nothing more, and may
    not even run. This order also protects other databases: migrations are undone only once the
    throwaway database is seen to hold what they built. A migration that fails is an error, not a
    difference.
    """
    contract_schema = (root / SNAPSHOT).read_text(encoding="utf-8")
    exclusions_text = (root / backend.exclusions).read_text(encoding="utf-8")
    server = local_test_server(root, environment)
    with throwaway_database(root, server, environment) as migration_environment:
        database = migration_environment["POSTGRES_DB"]
        empty_dump = schema_dump(root, server, database)

        run_migrations(root, backend.upgrade, migration_environment)
        dump = schema_dump(root, server, database)
        problems = difference_from_contract(
            contract_schema, dump, exclusions_text, backend, declared_tables
        )
        if problems:
            return ["the migrations do not build the contract schema:", *problems]

        run_migrations(root, backend.downgrade, migration_environment)
        undone_dump = schema_dump(root, server, database)
        problems = difference_from_empty(empty_dump, undone_dump, exclusions_text)
        if problems:
            return ["the migrations undone do not give back the empty schema:", *problems]

        run_migrations(root, backend.upgrade, migration_environment)
        dump = schema_dump(root, server, database)
        problems = difference_from_contract(
            contract_schema, dump, exclusions_text, backend, declared_tables
        )
        if problems:
            return ["the migrations applied again do not build the contract schema:", *problems]
    return []


def main(arguments: list[str], environment: Mapping[str, str], today: date) -> int:
    if len(arguments) != 1 or arguments[0] not in BACKENDS:
        known = "|".join(BACKENDS)
        sys.stderr.write(f"usage: python -m repo_checks.schema_comparison {known}\n")
        return 2
    root = Path.cwd()
    try:
        gaps = declared_gaps(root, arguments[0], today)
    except RefusedGapsError as refusal:
        sys.stderr.write(f"{refusal}\n")
        return 1
    problems = comparison_problems(root, BACKENDS[arguments[0]], environment, gaps.tables)
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    import os

    # The one read of the process environment (the services' names and ports, set by `mise`) and of
    # the clock (a gap holds until its end date).
    sys.exit(main(sys.argv[1:], os.environ, datetime.now(UTC).date()))  # noqa: TID251
