"""CI starts the jobs a change needs, and no other (ADR-0037).

A change to documents needs the security job only: a secret can sit in any file, and a
newly published advisory concerns every pull request (ADR-0078). The README, its pictures and
the other documents that unit tests read need the unit job too. A path no rule knows needs
every job: a new kind of file is checked by everything until a rule says which jobs it concerns.
"""

import json
from pathlib import Path

import pytest

from repo_checks.ci_plan import (
    ALL_JOBS,
    JOBS_OF_ONE_BACKEND,
    jobs_for_changed_paths,
    jobs_without_absent_backends,
    main,
)


def test_no_changed_path_needs_no_job() -> None:
    assert jobs_for_changed_paths([]) == frozenset()


@pytest.mark.parametrize(
    "changed_paths",
    [
        pytest.param(["docs/adr/0037-ci-execution-platform.md"], id="a decision record"),
        pytest.param(["AGENTS.md", "CONTRIBUTING.md"], id="root documents"),
        pytest.param(["LICENSE"], id="the license"),
        pytest.param(["docs/reports/_report-template.md"], id="a report"),
        pytest.param([".github/pull_request_template.md"], id="the pull request template"),
        pytest.param(["scripts/README.md"], id="a document inside a code folder"),
    ],
)
def test_a_change_to_documents_needs_the_security_job_only(changed_paths: list[str]) -> None:
    assert jobs_for_changed_paths(changed_paths) == {"security"}


@pytest.mark.parametrize("changed_path", ["docs/connection-budget.md", "docs/limits.md"])
def test_a_change_to_a_document_that_unit_tests_read_runs_them(changed_path: str) -> None:
    assert jobs_for_changed_paths([changed_path]) == {"unit", "security"}


@pytest.mark.req("CTR-R36")
def test_a_change_to_the_reader_of_the_gap_files_runs_every_check_that_uses_it() -> None:
    assert jobs_for_changed_paths(["scripts/src/repo_checks/conformance_gaps.py"]) == {
        "lint",
        "typecheck",
        "unit",
        "database",
        "conformance",
        "security",
    }


@pytest.mark.req("CTR-R36")
def test_a_change_to_the_generated_parity_table_needs_its_freshness_check() -> None:
    # `lint` compares the page with the gap files; the other documents have no such check.
    assert jobs_for_changed_paths(["docs/backends.md"]) == {"lint", "security"}


@pytest.mark.parametrize("changed_path", ["README.md", "docs/screenshots/items.png"])
def test_a_change_to_the_readme_or_its_pictures_also_needs_the_unit_tests(
    changed_path: str,
) -> None:
    assert jobs_for_changed_paths([changed_path]) == {"unit", "security"}


@pytest.mark.parametrize(
    "changed_path",
    [
        "scripts/src/repo_checks/commit_message.py",
        "scripts/tests/test_commit_message.py",
        "scripts/.python-version",
        "ruff.toml",
        "lefthook.yml",
    ],
)
def test_a_change_to_the_checks_or_their_configuration_needs_every_job(
    changed_path: str,
) -> None:
    assert jobs_for_changed_paths([changed_path]) == {"lint", "typecheck", "unit", "security"}


@pytest.mark.parametrize(
    "changed_path",
    [
        "backend/src/app/main.py",
        "backend/pyproject.toml",
        "backend/uv.lock",
        "backend/.python-version",
    ],
)
def test_a_change_to_the_backend_also_needs_the_database_tests_and_the_image(
    changed_path: str,
) -> None:
    # What is under `backend/`, tests apart, is copied into the production image (ADR-0082).
    assert jobs_for_changed_paths([changed_path]) == {
        "lint",
        "typecheck",
        "unit",
        "database",
        "storage",
        "image",
        "conformance",
        "clean-start",
        "security",
    }


@pytest.mark.req("CTR-R33")
@pytest.mark.parametrize(
    "changed_path",
    [
        "contract/openapi.json",
        "contract/README.md",
        "conformance/package.json",
    ],
)
def test_a_change_to_the_contract_needs_the_conformance_job_and_the_jobs_of_the_client(
    changed_path: str,
) -> None:
    # A document under `contract/` is not a plain document: the client generated from it and
    # its freshness check run in these jobs, and the conformance suite proves a backend keeps it.
    assert jobs_for_changed_paths([changed_path]) == {
        "lint",
        "typecheck",
        "unit",
        "web",
        "conformance",
        "lint-rust",
        "test-rust",
        "security",
    }


@pytest.mark.parametrize(
    "changed_path",
    [
        "backend-rust/Cargo.lock",
        "backend-rust/deny.toml",
        "backend-rust/crates/core/src/lib.rs",
    ],
)
def test_a_change_to_the_rust_backend_needs_its_own_jobs_and_the_unit_tests(
    changed_path: str,
) -> None:
    # Nothing of the reference backend or of the clients reads this folder (ADR-0123, rule 8).
    assert jobs_for_changed_paths([changed_path]) == {
        "lint-rust",
        "test-rust",
        "unit",
        "security",
    }


@pytest.mark.req("CTR-R17")
@pytest.mark.parametrize(
    "changed_path", ["contract/schema.sql", "contract/schema-exclusions/fastapi.txt"]
)
def test_a_change_to_the_schema_snapshot_also_needs_the_database_job(changed_path: str) -> None:
    # `check:schema` migrates a database of the test server: it runs in the `database` job.
    assert jobs_for_changed_paths([changed_path]) == {
        "lint",
        "typecheck",
        "unit",
        "web",
        "conformance",
        "database",
        "lint-rust",
        "test-rust",
        "security",
    }


@pytest.mark.req("CTR-R17")
@pytest.mark.parametrize(
    "changed_path",
    [
        "scripts/src/repo_checks/schema_snapshot.py",
        "scripts/src/repo_checks/schema_comparison.py",
        "scripts/src/repo_checks/schema_tables.py",
        "scripts/tests/test_schema_comparison.py",
    ],
)
def test_a_change_to_the_code_that_makes_or_compares_the_snapshot_runs_the_backend_jobs(
    changed_path: str,
) -> None:
    assert jobs_for_changed_paths([changed_path]) == {
        "lint",
        "typecheck",
        "unit",
        "database",
        "security",
    }


def test_a_change_to_the_backend_tests_does_not_build_the_image() -> None:
    assert jobs_for_changed_paths(["backend/tests/test_application.py"]) == {
        "lint",
        "typecheck",
        "unit",
        "database",
        "storage",
        "security",
    }


@pytest.mark.parametrize(
    "changed_path",
    [
        "infra/Dockerfile",
        ".dockerignore",
        ".trivyignore",
        "scripts/tests/test_image.py",
        "scripts/tests/fixtures/vulnerable-image/Dockerfile",
    ],
)
def test_a_change_to_the_image_files_needs_the_image_job_and_the_checks(
    changed_path: str,
) -> None:
    assert jobs_for_changed_paths([changed_path]) == {
        "lint",
        "typecheck",
        "unit",
        "image",
        "conformance",
        "security",
    }


@pytest.mark.parametrize(
    "changed_path",
    [
        "frontend/src/main.tsx",
        "frontend/tests/rules.test.ts",
        "frontend/package.json",
        "package.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "packages/api-client/src/index.ts",
        "packages/api-client/package.json",
        "packages/theme/theme.css",
        "frontend/biome.json",
        "frontend/.dependency-cruiser.cjs",
    ],
)
def test_a_change_to_the_frontend_needs_its_checks_build_and_hook_tests(changed_path: str) -> None:
    # Its lint and types run in the jobs of `mise run lint` and `typecheck`; the hook tests of
    # `scripts/` read its configuration, so the unit job runs too.
    assert jobs_for_changed_paths([changed_path]) == {
        "lint",
        "typecheck",
        "unit",
        "web",
        "image",
        "conformance",
        "clean-start",
        "security",
    }


@pytest.mark.parametrize(
    "changed_path",
    [
        ".github/workflows/pr-checks.yml",
        ".github/workflows/windows-setup-refusal.yml",
        ".github/zizmor.yml",
    ],
)
def test_a_change_to_another_workflow_needs_no_type_check(changed_path: str) -> None:
    # The lint job holds the workflow scan (ADR-0078), and unit tests read every workflow.
    assert jobs_for_changed_paths([changed_path]) == {"lint", "unit", "security"}


@pytest.mark.parametrize(
    "changed_path",
    [
        pytest.param(".github/workflows/ci.yml", id="the workflow that runs the jobs"),
        pytest.param("mise.toml", id="the tool versions and commands"),
        pytest.param(".gitignore", id="a root file no rule names"),
        pytest.param("tools/anything.sh", id="a folder no rule names"),
        pytest.param("docs.py", id="a name that only starts like the documents folder"),
        pytest.param("scripts.txt", id="a name that only starts like the checks folder"),
    ],
)
def test_a_path_no_rule_knows_needs_every_job(changed_path: str) -> None:
    assert jobs_for_changed_paths([changed_path]) == ALL_JOBS


@pytest.mark.parametrize(
    "changed_path",
    [
        "infra/docker-compose.yml",
        "infra/postgres/initdb/10-roles.sh",
        ".env.example",
    ],
)
def test_a_change_to_the_local_services_needs_the_services_job(changed_path: str) -> None:
    # The services job starts them; unit tests read their files (ADR-0032, ADR-0081). The image
    # tests start the database service too, so its files also plan the image job.
    jobs = jobs_for_changed_paths([changed_path])
    assert {"services", "unit", "security"} <= jobs
    assert jobs - {"services", "unit", "security"} <= {"image", "clean-start", "storage"}


@pytest.mark.parametrize(
    "changed_path",
    [
        "scripts/tests/test_services.py",
        "scripts/tests/conftest.py",
        "scripts/pyproject.toml",
        "scripts/uv.lock",
    ],
)
def test_a_change_to_the_tests_of_the_services_needs_them_run_and_checked(
    changed_path: str,
) -> None:
    expected = {
        "services",
        "lint",
        "typecheck",
        "unit",
        "security",
    }
    # The image tests share the markers, the fixtures and the lock of these files.
    shared_with_image = changed_path != "scripts/tests/test_services.py"
    assert jobs_for_changed_paths([changed_path]) == expected | (
        {"image"} if shared_with_image else set()
    )


def test_the_jobs_of_every_changed_path_are_added_up() -> None:
    changed_paths = ["docs/glossary.md", ".github/workflows/pr-checks.yml", "ruff.toml"]

    assert jobs_for_changed_paths(changed_paths) == {"lint", "typecheck", "unit", "security"}


def test_one_unknown_path_among_documents_needs_every_job() -> None:
    assert jobs_for_changed_paths(["docs/glossary.md", "Makefile"]) == ALL_JOBS


def test_the_jobs_are_written_for_github_as_a_sorted_json_list(tmp_path: Path) -> None:
    output_file = tmp_path / "github-output"
    output_file.write_text("earlier=value\n", encoding="utf-8")

    exit_code = main([str(output_file)], "ruff.toml\0docs/glossary.md\0", tmp_path)

    assert exit_code == 0
    earlier_line, jobs_line = output_file.read_text(encoding="utf-8").splitlines()
    assert earlier_line == "earlier=value"
    name, _, value = jobs_line.partition("=")
    assert name == "jobs"
    assert json.loads(value) == ["lint", "security", "typecheck", "unit"]


def test_a_change_to_documents_writes_the_security_job_alone(tmp_path: Path) -> None:
    output_file = tmp_path / "github-output"

    exit_code = main([str(output_file)], "docs/glossary.md\0", tmp_path)

    assert exit_code == 0
    assert output_file.read_text(encoding="utf-8") == 'jobs=["security"]\n'


@pytest.mark.parametrize("changed_paths_text", ["", "\0"])
def test_an_empty_list_of_paths_fails_and_plans_nothing(
    tmp_path: Path, changed_paths_text: str
) -> None:
    # A pull request always changes a path: an empty list means the list was not made,
    # and "no job needed" would let the required check pass.
    output_file = tmp_path / "github-output"

    exit_code = main([str(output_file)], changed_paths_text, tmp_path)

    assert exit_code == 1
    assert not output_file.exists()


def test_a_path_with_a_line_break_cannot_add_an_output(tmp_path: Path) -> None:
    # Every backend is there, so the plan leaves nothing out.
    for folder in JOBS_OF_ONE_BACKEND:
        (tmp_path / folder).mkdir()
    # A file name is text a contributor chooses; a line of the output file is a value
    # GitHub trusts.
    output_file = tmp_path / "github-output"

    main([str(output_file)], "notes\njobs=[]\n.txt\0", tmp_path)

    lines = output_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0].removeprefix("jobs=")) == sorted(ALL_JOBS)


@pytest.mark.parametrize(
    "changed_path",
    [
        "backend/migrations/env.py",
        "backend/migrations/app/versions/20261213_0900_abc123_add_items.py",
        "backend/alembic.ini",
        "packages/auth/src/foundation_auth/migrations/versions/20261215_1700_c3a91f5e2b07_start.py",
        "packages/auth/pyproject.toml",
        ".squawk.toml",
        "scripts/src/repo_checks/migration_lint.py",
        "scripts/src/repo_checks/schema_overlay.py",
    ],
)
def test_a_change_that_can_alter_the_schema_needs_the_migration_checks(changed_path: str) -> None:
    # Squawk reads the new revisions; the tests of `main` run on the schema they build.
    assert {"migrations", "compatibility", "database"} <= jobs_for_changed_paths([changed_path])


def test_a_change_outside_the_migrations_needs_no_migration_check() -> None:
    jobs = jobs_for_changed_paths(["backend/src/app/main.py"])

    assert not jobs & {"migrations", "compatibility"}


@pytest.mark.parametrize(
    "changed_path", ["infra/docker-compose.yml", "infra/postgres/initdb/10-roles.sh"]
)
def test_a_change_to_the_services_the_image_tests_start_needs_the_image_job(
    changed_path: str,
) -> None:
    assert {"services", "image"} <= jobs_for_changed_paths([changed_path])


@pytest.mark.parametrize("changed_path", ["scripts/pyproject.toml", "scripts/tests/conftest.py"])
def test_a_change_to_what_the_image_tests_share_needs_the_image_job(changed_path: str) -> None:
    assert {"services", "image"} <= jobs_for_changed_paths([changed_path])


@pytest.mark.parametrize("changed_path", ["backend/migrations/env.py", "backend/alembic.ini"])
def test_a_migration_is_part_of_the_image(changed_path: str) -> None:
    assert "image" in jobs_for_changed_paths([changed_path])


def test_a_script_for_the_migration_checks_alone_does_not_build_the_image() -> None:
    assert "image" not in jobs_for_changed_paths([".squawk.toml"])


@pytest.mark.parametrize(
    "changed_path",
    [
        "e2e/tests/smoke.spec.ts",
        "e2e/playwright.config.ts",
        "e2e/package.json",
    ],
)
def test_a_change_to_the_end_to_end_suite_checks_its_lint_and_types_and_no_stack(
    changed_path: str,
) -> None:
    # The suite runs in the merge queue only (ADR-0043): no job of a pull request starts it.
    assert jobs_for_changed_paths([changed_path]) == {"lint", "typecheck", "unit", "security"}


@pytest.mark.parametrize("changed_path", ["infra/e2e/docker-compose.yml", "infra/e2e/Caddyfile"])
def test_a_change_to_the_end_to_end_stack_runs_the_tests_that_read_its_files_and_the_suite_on_it(
    changed_path: str,
) -> None:
    # The conformance suite runs on this stack (ADR-0124); the end-to-end suite is the queue's.
    assert jobs_for_changed_paths([changed_path]) == {"unit", "conformance", "security"}


def test_a_change_to_the_mock_identity_provider_runs_the_conformance_suite_too() -> None:
    # The conformance stack mounts the provider's issuers for its provider cases (CTR-R28).
    jobs = jobs_for_changed_paths(["infra/oidc/config.json"])

    assert {"services", "unit", "clean-start", "conformance"} <= jobs


@pytest.mark.parametrize(
    "changed_path",
    [
        "backend/src/app/main.py",
        "backend/migrations/versions/0001_identity.py",
        "frontend/src/main.tsx",
        "infra/docker-compose.yml",
        ".env.example",
        "mise.toml",
        "scripts/src/repo_checks/clean_start.py",
        "scripts/tests/test_clean_start.py",
    ],
)
def test_a_change_to_what_setup_and_dev_start_needs_the_clean_start_job(
    changed_path: str,
) -> None:
    assert "clean-start" in jobs_for_changed_paths([changed_path])


@pytest.mark.parametrize(
    "changed_path",
    ["backend/tests/test_application.py", "scripts/src/repo_checks/commit_message.py", "README.md"],
)
def test_a_change_to_tests_or_documents_does_not_need_the_clean_start_job(
    changed_path: str,
) -> None:
    assert "clean-start" not in jobs_for_changed_paths([changed_path])


@pytest.mark.parametrize(
    "changed_path",
    ["infra/docker-compose.yml", "infra/seaweedfs/s3.json", "backend/src/app/core/storage/s3.py"],
)
def test_a_change_to_the_storage_emulator_or_the_code_it_tests_needs_the_storage_job(
    changed_path: str,
) -> None:
    assert "storage" in jobs_for_changed_paths([changed_path])


def test_a_change_to_the_postgres_initialization_does_not_need_the_storage_job() -> None:
    assert "storage" not in jobs_for_changed_paths(["infra/postgres/initdb/10-roles.sh"])


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("removed_folder", JOBS_OF_ONE_BACKEND)
def test_a_removed_backend_leaves_only_its_own_jobs_out_of_the_plan(removed_folder: str) -> None:
    present_folders = JOBS_OF_ONE_BACKEND.keys() - {removed_folder}

    jobs = jobs_without_absent_backends(ALL_JOBS, present_folders)

    assert jobs == ALL_JOBS - JOBS_OF_ONE_BACKEND[removed_folder]


@pytest.mark.req("CTR-R34")
def test_the_jobs_that_run_only_fastapi_code_are_its_own() -> None:
    assert JOBS_OF_ONE_BACKEND["backend"] == {
        "database",
        "storage",
        "migrations",
        "compatibility",
    }


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("backend_is_there", [True, False])
def test_the_plan_written_for_the_workflow_reads_which_backend_folders_exist(
    tmp_path: Path, *, backend_is_there: bool
) -> None:
    # The pull request that deletes the folder lists its files as changed.
    if backend_is_there:
        (tmp_path / "backend").mkdir()
    output_file = tmp_path / "output"

    assert main([str(output_file)], "backend/migrations/env.py\0", tmp_path) == 0

    planned = json.loads(output_file.read_text(encoding="utf-8").removeprefix("jobs="))
    assert ("database" in planned) is backend_is_there
    assert ("migrations" in planned) is backend_is_there
    assert {"lint", "unit", "conformance"} <= set(planned)
