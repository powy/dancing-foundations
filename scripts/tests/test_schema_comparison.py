"""A backend's migrations build the contract schema, or the comparison says what differs (ADR-0121).

No second backend exists yet: a stand-in plays its part. Its one migration is plain SQL run by
`psql`, written from `contract/schema.sql` in an order of its own, so its database has another
history than Alembic's. The tests marked `schema_comparison` run it on the test server
(`mise run test:schema-compare`); the others need nothing.
"""

import os
import re
import tomllib
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path

import pytest

from repo_checks import schema_comparison
from repo_checks.schema_comparison import (
    BACKENDS,
    comparison_problems,
    difference_from_contract,
)
from repo_checks.schema_snapshot import (
    FASTAPI,
    MIGRATION_URL_VARIABLE,
    SNAPSHOT,
    BackendSchema,
    local_test_server,
    run_migrations,
)

type MakeStandIn = Callable[..., BackendSchema]

TODAY = date(2027, 3, 1)

CONTRACT_SCHEMA = "CREATE TABLE public.items (\n    id uuid NOT NULL\n);\n"
DUMP = """\
--
-- Name: items; Type: TABLE; Schema: public; Owner: app_owner
--

CREATE TABLE public.items (
    id uuid NOT NULL
);


--
-- Name: standin_migrations; Type: TABLE; Schema: public; Owner: app_owner
--

CREATE TABLE public.standin_migrations (
    version text
);


--
-- PostgreSQL database dump complete
--
"""
EXCLUSIONS = "standin_migrations\nstandin_queue_jobs\n"
STAND_IN = BackendSchema(
    exclusions=Path("contract/schema-exclusions/standin.txt"),
    bookkeeping_tables=("standin_migrations",),
    job_engine_word="standin_queue",
    upgrade=("standin", "up"),
    downgrade=("standin", "down"),
)

# Runs a file of SQL as the owner role, on the database the comparison names, and writes down which.
MIGRATION_TOOL = """#!/bin/sh
echo "$POSTGRES_PORT $POSTGRES_DB ${{{url_variable}##*@}}" >> {databases_file}
exec docker compose exec -T postgres-test psql --quiet --single-transaction \\
  --set ON_ERROR_STOP=1 --username {owner} --dbname "$POSTGRES_DB" --file - < "$1"
"""
# The tables private to the stand-in. As with real tools, going back empties the bookkeeping table
# and leaves it.
PRIVATE_TABLES = """
CREATE TABLE IF NOT EXISTS public.standin_migrations (version text);
CREATE TABLE public.standin_queue_jobs (id bigint);
"""
STATEMENT_START = re.compile(r"\n\n(?=ALTER|CREATE|GRANT|REVOKE)")
# The order in which statements can run; the rights on the schema come with the empty database.
RUN_ORDER = (
    r"CREATE FUNCTION",
    r"CREATE TABLE",
    r"ALTER TABLE .*(PRIMARY KEY|UNIQUE)",
    r"ALTER TABLE",
    r"CREATE (UNIQUE )?INDEX",
    r"CREATE TRIGGER",
    r"(GRANT|REVOKE) (?!USAGE ON SCHEMA)",
)


def runnable_schema(contract_schema: str) -> str:
    """Order the statements of the contract schema so they run, each kind from last to first."""
    remaining = list(reversed(STATEMENT_START.split(contract_schema.strip())))
    ordered: list[str] = []
    for kind in RUN_ORDER:
        matching = [text for text in remaining if re.match(kind, text, re.DOTALL)]
        ordered += matching
        remaining = [text for text in remaining if text not in matching]
    assert all("ON SCHEMA public" in text for text in remaining), (
        f"add their kind to RUN_ORDER, and to undoing() if it must be dropped: {remaining}"
    )
    return "\n\n".join(ordered) + "\n"


def undoing(schema: str) -> str:
    tables = re.findall(r"^CREATE TABLE (\S+)", schema, re.MULTILINE)
    functions = re.findall(r"^CREATE FUNCTION ([^(\s]+)", schema, re.MULTILINE)
    return (
        f"DROP TABLE IF EXISTS {', '.join(tables)}, public.standin_queue_jobs;\n"
        f"DROP FUNCTION IF EXISTS {', '.join(functions)};\n"
    )


@pytest.fixture
def databases_file(tmp_path: Path) -> Path:
    return tmp_path / "databases.txt"


@pytest.fixture
def make_stand_in(repository_root: Path, tmp_path: Path, databases_file: Path) -> MakeStandIn:
    """Return what makes the stand-in backend, with a fault planted in its migration if asked."""

    def make(
        *, change: Callable[[str], str] = str, before: str = "", undo_change: str = ""
    ) -> BackendSchema:
        schema = runnable_schema((repository_root / SNAPSHOT).read_text(encoding="utf-8"))
        changed_schema = change(schema)
        tool = tmp_path / "standin.sh"
        tool.write_text(
            MIGRATION_TOOL.format(
                url_variable=MIGRATION_URL_VARIABLE,
                databases_file=databases_file,
                owner=local_test_server(repository_root, os.environ).owner,
            ),
            encoding="utf-8",
        )
        up, down = tmp_path / "up.sql", tmp_path / "down.sql"
        up.write_text(before + PRIVATE_TABLES + changed_schema, encoding="utf-8")
        down.write_text(undoing(schema) + undo_change, encoding="utf-8")
        exclusions = tmp_path / "standin.txt"
        exclusions.write_text(EXCLUSIONS, encoding="utf-8")
        return BackendSchema(
            exclusions=exclusions,
            bookkeeping_tables=STAND_IN.bookkeeping_tables,
            job_engine_word=STAND_IN.job_engine_word,
            upgrade=("sh", str(tool), str(up)),
            downgrade=("sh", str(tool), str(down)),
        )

    return make


def replacing(old: str, new: str) -> Callable[[str], str]:
    def change(schema: str) -> str:
        assert old in schema, f"nothing to change: {old}"
        return schema.replace(old, new, 1)

    return change


def adding(statement: str) -> Callable[[str], str]:
    return lambda schema: schema + statement


# --- what needs no database


@pytest.mark.req("CTR-R35")
def test_the_same_schema_without_the_private_objects_has_no_difference() -> None:
    assert difference_from_contract(CONTRACT_SCHEMA, DUMP, "standin_migrations\n", STAND_IN) == []


@pytest.mark.req("CTR-R35")
def test_a_different_schema_is_shown_line_by_line() -> None:
    dump = DUMP.replace("id uuid NOT NULL", "id uuid")

    problems = difference_from_contract(CONTRACT_SCHEMA, dump, "standin_migrations\n", STAND_IN)

    assert len(problems) == 1
    assert "-    id uuid NOT NULL" in problems[0].splitlines()
    assert "+    id uuid" in problems[0].splitlines()


@pytest.mark.req("CTR-R18")
def test_an_exclusion_file_cannot_hide_a_table_of_the_contract() -> None:
    names = "items\nstandin_migrations\n"

    problems = difference_from_contract("\n", DUMP, names, STAND_IN)

    assert any(problem.startswith("items: neither") for problem in problems)


@pytest.mark.req("CTR-R18")
def test_the_private_names_of_another_backend_are_refused() -> None:
    names = "alembic_version\nstandin_migrations\n"

    problems = difference_from_contract(CONTRACT_SCHEMA, DUMP, names, STAND_IN)

    assert any("alembic_version: neither" in problem for problem in problems)


@pytest.mark.req("CTR-R35")
def test_every_backend_has_its_own_exclusion_file_and_calls_its_tool_directly(
    repository_root: Path,
) -> None:
    assert BACKENDS["fastapi"] is FASTAPI
    for name, backend in BACKENDS.items():
        assert backend.exclusions == Path(f"contract/schema-exclusions/{name}.txt")
        assert (repository_root / backend.exclusions).is_file()
        # `mise` would name the development database again, and the comparison undoes migrations.
        assert "mise" not in (*backend.upgrade, *backend.downgrade)


@pytest.mark.req("CTR-R35")
def test_the_command_fails_with_the_problems_of_the_backend_named_and_passes_without_any(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    environment = {"POSTGRES_TEST_PORT": "5433"}
    compared: list[tuple[BackendSchema, Mapping[str, str], frozenset[str]]] = []
    found = ["a difference"]

    def record(
        _root: Path, backend: BackendSchema, given: Mapping[str, str], tables: frozenset[str]
    ) -> list[str]:
        compared.append((backend, given, tables))
        return found

    monkeypatch.setattr(schema_comparison, "BACKENDS", {"fastapi": FASTAPI, "standin": STAND_IN})
    monkeypatch.setattr(schema_comparison, "comparison_problems", record)

    assert schema_comparison.main(["standin"], environment, TODAY) == 1
    assert "a difference" in capsys.readouterr().err
    found.clear()
    assert schema_comparison.main(["standin"], environment, TODAY) == 0
    assert compared == [(STAND_IN, environment, frozenset())] * 2


@pytest.mark.req("CTR-R35")
@pytest.mark.parametrize("arguments", [[], ["fastapi", "nest"], ["unknown"]])
def test_the_command_compares_one_backend_it_knows(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert schema_comparison.main(arguments, {}, TODAY) == 2
    assert "fastapi" in capsys.readouterr().err


@pytest.mark.req("CTR-R35")
def test_the_tasks_start_the_test_server_first(repository_root: Path) -> None:
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]

    for name in ("schema-compare", "test:schema-compare"):
        assert tasks[name]["depends"] == ["services:test"]
    assert "repo_checks.schema_comparison" in tasks["schema-compare"]["run"]
    assert "pytest -m schema_comparison" in tasks["test:schema-compare"]["run"]


@pytest.mark.req("CTR-R36")
def test_a_table_not_built_yet_passes_only_when_it_is_declared() -> None:
    contract_schema = CONTRACT_SCHEMA + "\nCREATE TABLE public.notes (\n    id uuid NOT NULL\n);\n"

    def problems_leaving_out(contract: str, *tables: str) -> list[str]:
        return difference_from_contract(
            contract, DUMP, "standin_migrations\n", STAND_IN, frozenset(tables)
        )

    assert problems_leaving_out(contract_schema) != []
    assert problems_leaving_out(contract_schema, "notes") == []
    # Another difference still fails, and a table being built is left out of both schemas.
    other_difference = contract_schema.replace("items (\n    id uuid", "items (\n    id text")
    assert "+    id uuid NOT NULL" in problems_leaving_out(other_difference, "notes")[0]
    assert problems_leaving_out(other_difference, "notes", "items") == []


@pytest.mark.req("CTR-R36")
def test_the_command_reads_the_tables_of_the_gap_file_and_refuses_an_expired_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    left_out: list[frozenset[str]] = []

    def record(*arguments: object) -> list[str]:
        tables = arguments[-1]
        assert isinstance(tables, frozenset)
        left_out.append(tables)
        return []

    monkeypatch.setattr(schema_comparison, "BACKENDS", {"standin": STAND_IN})
    monkeypatch.setattr(schema_comparison, "comparison_problems", record)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "backend-standin").mkdir()
    (tmp_path / "backend-standin/conformance-gaps.toml").write_text(
        '[[gaps]]\ntable = "items"\nreason = "Not built yet."\nexpires = 2027-03-02\n',
        encoding="utf-8",
    )

    assert schema_comparison.main(["standin"], {}, TODAY) == 0
    assert left_out == [frozenset({"items"})]
    assert schema_comparison.main(["standin"], {}, date(2027, 3, 2)) == 1
    assert "expired on 2027-03-02" in capsys.readouterr().err
    assert len(left_out) == 1


# --- on the test server


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R36")
def test_migrations_without_a_declared_table_pass_up_down_and_up_again(
    repository_root: Path, make_stand_in: MakeStandIn
) -> None:
    # Another table refers to `files`, and a trigger of `files` has a function of its own.
    stand_in = make_stand_in(
        change=adding(
            "DROP TABLE public.files CASCADE;\n"
            "DROP FUNCTION public.files_keep_published_description();\n"
        )
    )

    assert comparison_problems(repository_root, stand_in, os.environ, frozenset({"files"})) == []
    undeclared = "\n".join(comparison_problems(repository_root, stand_in, os.environ))
    assert "-CREATE FUNCTION public.files_keep_published_description" in undeclared


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R35")
def test_two_tools_that_build_the_contract_schema_give_the_same_snapshot(
    repository_root: Path, make_stand_in: MakeStandIn
) -> None:
    assert comparison_problems(repository_root, make_stand_in(), os.environ) == []


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R35")
def test_the_reference_backend_passes_its_own_comparison(
    repository_root: Path, fastapi_backend: None
) -> None:
    assert comparison_problems(repository_root, FASTAPI, os.environ) == []


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R35")
@pytest.mark.parametrize(
    ("change", "shown"),
    [
        pytest.param(
            replacing(
                "CREATE INDEX ix_files_account_id ON public.files USING btree (account_id);", ""
            ),
            "-CREATE INDEX ix_files_account_id",
            id="an index is missing",
        ),
        pytest.param(
            replacing("CONSTRAINT pk_items ", "CONSTRAINT items_pkey "),
            "+    ADD CONSTRAINT items_pkey",
            id="a constraint has another name",
        ),
        pytest.param(
            adding("GRANT DELETE ON TABLE public.accounts TO app_user;\n"),
            "+GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.accounts",
            id="the application role has one more right",
        ),
        pytest.param(
            replacing("    SET search_path TO 'pg_catalog', 'pg_temp'\n", ""),
            "-    SET search_path TO",
            id="a function has no search path",
        ),
        pytest.param(
            adding("ALTER TABLE public.items ALTER COLUMN title SET DEFAULT 'none';\n"),
            "+    title text DEFAULT 'none'::text",
            id="a column has another default",
        ),
        pytest.param(
            replacing(
                "    title text NOT NULL,\n    description text,\n",
                "    description text,\n    title text NOT NULL,\n",
            ),
            "+    description text,",
            id="the columns are in another order",
        ),
        pytest.param(
            adding("CREATE TABLE public.leftovers (id uuid);\n"),
            "+CREATE TABLE public.leftovers",
            id="a table is not in the contract",
        ),
        pytest.param(
            adding("CREATE TABLE public.standin_queue_archive (id bigint);\n"),
            "objects of 'standin_queue': list them in the exclusion file",
            id="an object of the job engine is not listed",
        ),
    ],
)
def test_a_planted_difference_fails(
    repository_root: Path,
    make_stand_in: MakeStandIn,
    change: Callable[[str], str],
    shown: str,
) -> None:
    problems = comparison_problems(repository_root, make_stand_in(change=change), os.environ)

    assert shown in "\n".join(problems)


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R35")
def test_migrations_that_leave_something_when_undone_fail(
    repository_root: Path, make_stand_in: MakeStandIn
) -> None:
    stand_in = make_stand_in(undo_change="CREATE TABLE public.leftovers (id uuid);\n")

    problems = "\n".join(comparison_problems(repository_root, stand_in, os.environ))

    assert "undone" in problems
    assert "+CREATE TABLE public.leftovers" in problems


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R35")
def test_migrations_that_build_another_schema_the_second_time_fail(
    repository_root: Path, make_stand_in: MakeStandIn
) -> None:
    second_time_only = """
DO $$ BEGIN
    IF to_regclass('public.standin_migrations') IS NOT NULL THEN
        CREATE TABLE public.leftovers (id uuid);
    END IF;
END $$;
"""
    stand_in = make_stand_in(before=second_time_only)

    problems = "\n".join(comparison_problems(repository_root, stand_in, os.environ))

    assert "applied again" in problems
    assert "+CREATE TABLE public.leftovers" in problems


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R35")
def test_a_failing_migration_is_an_error_and_its_database_is_dropped(
    repository_root: Path, make_stand_in: MakeStandIn, databases_file: Path
) -> None:
    stand_in = make_stand_in(change=adding("SELECT no_such_function();\n"))

    with pytest.raises(RuntimeError, match="no_such_function"):
        comparison_problems(repository_root, stand_in, os.environ)

    with pytest.raises(RuntimeError, match=r'database "snapshot_[0-9a-f]+" does not exist'):
        run_on_the_same_database(repository_root, stand_in, databases_file)


def run_on_the_same_database(root: Path, stand_in: BackendSchema, databases_file: Path) -> None:
    port, database, _ = databases_file.read_text(encoding="utf-8").split()
    run_migrations(
        root,
        stand_in.downgrade,
        {**os.environ, "POSTGRES_PORT": port, "POSTGRES_DB": database},
    )


@pytest.mark.schema_comparison
@pytest.mark.req("CTR-R35")
def test_the_migrations_never_reach_the_development_database(
    repository_root: Path, make_stand_in: MakeStandIn, databases_file: Path
) -> None:
    development = {
        "POSTGRES_PORT": "5432",
        "POSTGRES_DB": "app",
        MIGRATION_URL_VARIABLE: "postgresql+psycopg://app_owner:x@127.0.0.1:5432/app",
    }

    comparison_problems(repository_root, make_stand_in(), os.environ | development)

    test_port = local_test_server(repository_root, os.environ).port
    runs = [line.split() for line in databases_file.read_text(encoding="utf-8").splitlines()]
    assert len(runs) == 3
    for port, database, address in runs:
        assert (port, database[:9]) == (test_port, "snapshot_")
        assert address == f"127.0.0.1:{test_port}/{database}"
