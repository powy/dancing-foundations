"""Which CI jobs a change needs, from the paths it touches (ADR-0037).

A project may keep one backend and delete the others (ADR-0123, rule 10): the jobs that run only
a deleted backend's code are left out of the plan.

The workflow starts each job only when it is listed here, and the final check reads the
same list to know which jobs had to run (`repo_checks.ci_verdict`).
"""

import json
import sys
from collections.abc import Mapping, Set
from pathlib import Path

# Every job the workflow may start. The workflow's own two jobs (the one that calls this
# module, and the final check) always run and are not listed.
ALL_JOBS = frozenset(
    {
        "lint",
        "typecheck",
        "unit",
        "security",
        "renovate",
        "services",
        "storage",
        "database",
        "migrations",
        "compatibility",
        "web",
        "image",
        "conformance",
        "clean-start",
        "lint-rust",
        "test-rust",
    }
)
NO_JOBS: frozenset[str] = frozenset()
# The documents the backend's unit tests compare with the code and the settings.
TESTED_DOCUMENTS = frozenset({"docs/connection-budget.md", "docs/limits.md"})
TESTED_DOCUMENT_JOBS = frozenset({"unit"})
# The jobs that run one backend's code and nothing else, by the backend's folder: without the
# folder they could only fail. The other jobs check the whole repository or the chosen backend.
JOBS_OF_ONE_BACKEND: Mapping[str, frozenset[str]] = {
    "backend": frozenset({"database", "storage", "migrations", "compatibility"}),
    "backend-rust": frozenset({"lint-rust", "test-rust"}),
}
# Whatever the path: a secret can sit in any file, and a newly published advisory
# concerns every pull request (ADR-0078).
EVERY_CHANGE_JOBS = frozenset({"security"})

# The repository's own checks and the tests of its tool configuration, and the backend, whose
# lint, types and tests run in the same three jobs (`mise run lint`, `typecheck`, `test:unit`).
CHECKS_JOBS = frozenset({"lint", "typecheck", "unit"})
# The backend's tests that need the test database, with its migrations (ADR-0011, ADR-0075).
BACKEND_JOBS = CHECKS_JOBS | {"database"}
# The frontend: its lint (Biome, dependency-cruiser) and types run in the `lint` and `typecheck`
# jobs through `mise run lint` and `typecheck`; the `web` job builds it and runs its tests. The
# unit tests of the git hooks run Biome and tsc from a copy of the frontend's configuration, so a
# change to it can break them.
FRONTEND_JOBS = frozenset(
    {"lint", "typecheck", "unit", "web", "image", "conformance", "clean-start"}
)
# The pnpm workspace (ADR-0102): its root files, its one lockfile and the packages the web application
# uses. The end-to-end suite's lint and types run in `lint` and `typecheck` too, so the frontend's
# jobs cover them. Each project added to the workspace later gets its own rule.
WORKSPACE_PATHS = ("package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "packages/")
# The production image holds the backend and the built frontend, so a change to either builds and
# scans it (ADR-0082, ADR-0078). Its own files, and the tests that read them, need the image job and
# the unit tests; the tests of the image itself live in `scripts/`.
IMAGE_JOBS = frozenset({"image", "unit"})
# The conformance suite runs on the production image too: whatever builds a different image runs it.
CONFORMANCE_JOBS = frozenset({"conformance"})
IMAGE_FILES = frozenset({"infra/Dockerfile", ".dockerignore", ".trivyignore"})
# The image tests start the `postgres` service and use its roles (ADR-0081).
# The files the image tests share with the services tests: the markers, the fixtures, the lock.
IMAGE_TEST_SUPPORT = frozenset(
    {"scripts/pyproject.toml", "scripts/uv.lock", "scripts/tests/conftest.py"}
)
IMAGE_SERVICE_PATHS = ("infra/docker-compose.yml", "infra/postgres/")
# The storage tests run the contract of file storage against the S3 emulator (ADR-0057): the
# backend's code and tests, the emulator's service and its configuration can break them.
STORAGE_JOBS = frozenset({"storage"})
STORAGE_SERVICE_PATHS = ("infra/seaweedfs/",)
COMPOSE_FILE = "infra/docker-compose.yml"
IMAGE_TESTS = frozenset({"scripts/tests/test_image.py"})
# The backend's tests are not in the image (`.dockerignore`); what else is under `backend/` is.
BACKEND_TESTS_FOLDER = "backend/tests/"
# The revisions of a pull request: Squawk reads their SQL, and the tests of `main` run on the
# schema they build (ADR-0075). Anything else in the backend cannot change that schema.
MIGRATION_JOBS = BACKEND_JOBS | {"migrations", "compatibility"}
# The authentication package holds its own migration series (ADR-0011, ADR-0046) and is installed
# by the backend into the image: a change to it can alter the schema and the image.
AUTH_PACKAGE_FOLDER = "packages/auth/"
MIGRATION_FILES = frozenset(
    {
        "backend/alembic.ini",
        ".squawk.toml",
        "scripts/src/repo_checks/migration_lint.py",
        "scripts/src/repo_checks/schema_overlay.py",
    }
)
# The clean-start job runs `mise run setup` then `mise run dev` on a clean runner, so what those
# start, the services, the backend's code and migrations, the frontend and the environment file,
# can break it, and so can its own module and tests (ADR-0035).
CLEAN_START_JOBS = frozenset({"clean-start"})
CLEAN_START_FILES = frozenset(
    {
        "scripts/src/repo_checks/clean_start.py",
        "scripts/tests/test_clean_start.py",
    }
)
# The tests that start the conformance stack, and the one they take their `Stack` from.
CONFORMANCE_DRIVER_FILES = frozenset(
    {"scripts/tests/test_conformance_stack.py", "scripts/tests/test_end_to_end_stack.py"}
)
CHECKS_CONFIGURATION_FILES = frozenset({"ruff.toml", "lefthook.yml"})
# The one document a unit test reads with its pictures: each picture shown is one the script takes.
README_FILE = "README.md"
README_PICTURES_FOLDER = "docs/screenshots/"
README_JOBS = frozenset({"unit"})
# The lint job holds the workflow scan (ADR-0078), and unit tests read every workflow.
WORKFLOW_JOBS = frozenset({"lint", "unit"})
# Renovate's own validator reads it, and unit tests hold the project's choices (ADR-0038).
RENOVATE_CONFIGURATION = "renovate.json"
RENOVATE_JOBS = frozenset({"renovate", "unit"})
# The local services and their database roles: the services job starts them (ADR-0032,
# ADR-0081), and unit tests read their files. The tests that start them live in `scripts/`.
SERVICES_JOBS = frozenset({"services", "unit"})
SERVICES_FILES = frozenset({".env.example"})
SERVICES_TESTS = frozenset(
    {
        "scripts/tests/test_services.py",
        "scripts/tests/conftest.py",
        "scripts/pyproject.toml",
        "scripts/uv.lock",
    }
)
# The end-to-end suite and the stack it runs on (ADR-0101). Neither is a job of a pull request: the
# suite runs in the merge queue only, in a workflow of its own (ADR-0043). A pull request checks
# the suite's lint and types, which `lint` and `typecheck` run, and the tests that read its files.
E2E_SUITE_FOLDER = "e2e/"
E2E_STACK_FOLDER = "infra/e2e/"
E2E_STACK_JOBS = frozenset({"unit", "conformance"})
# The mock identity provider's issuers: the services start it for the backend's tests, and the
# conformance stack mounts the same configuration for its provider cases (CTR-R28).
OIDC_PROVIDER_FOLDER = "infra/oidc/"
# The Rust backend, which no job of another backend or of a client reads (ADR-0123, rule 8). Its
# lockfile is scanned by the security job, which every change runs.
RUST_FOLDER = "backend-rust/"
RUST_JOBS = frozenset({"lint-rust", "test-rust"})
# The contract folder and the conformance suite (ADR-0120, ADR-0123): a change runs the conformance job and the jobs of every
# client. The conformance job runs the suite on the production image; the one client is the frontend's, whose lint (the
# freshness of the document and of the client), types and tests run in these jobs. Each backend
# or client added later is one more entry in the union, and the conformance job one more job.
CONTRACT_PATHS = ("contract/", "conformance/")
CONTRACT_JOBS = CHECKS_JOBS | {"web", "conformance"} | RUST_JOBS
# The schema snapshot is produced by migrating a database of the test server: a change to it, to what
# it leaves out, or to the code that makes it or compares a backend's schema with it also runs the
# `database` job, where `check:schema` and `test:schema-compare` are (CTR-R17, CTR-R35).
SCHEMA_SNAPSHOT_PATHS = (
    "contract/schema.sql",
    "contract/schema-exclusions/",
    "scripts/src/repo_checks/schema_snapshot.py",
    "scripts/tests/test_schema_snapshot.py",
    "scripts/src/repo_checks/schema_comparison.py",
    "scripts/src/repo_checks/schema_tables.py",
    "scripts/tests/test_schema_comparison.py",
)
# The reader of the gap files: the schema comparison and the conformance run both use it (CTR-R36).
GAPS_READER = "scripts/src/repo_checks/conformance_gaps.py"
# The one document `mise run lint` reads: its parity table is generated from the gap files (CTR-R36).
PARITY_PAGE = "docs/backends.md"
# A change to the workflow that runs the jobs can break any of them.
CI_WORKFLOW = ".github/workflows/ci.yml"


def jobs_for_changed_paths(changed_paths: list[str]) -> frozenset[str]:
    """Return the jobs a change to these paths needs; a path no rule knows needs them all."""
    jobs: frozenset[str] = NO_JOBS
    for changed_path in changed_paths:
        jobs |= EVERY_CHANGE_JOBS | _jobs_for_path(changed_path)
    return jobs


def jobs_without_absent_backends(jobs: frozenset[str], present_folders: Set[str]) -> frozenset[str]:
    """Return the jobs without those of the backends whose folder is not in the repository."""
    absent_jobs = [
        backend_jobs
        for folder, backend_jobs in JOBS_OF_ONE_BACKEND.items()
        if folder not in present_folders
    ]
    return jobs.difference(*absent_jobs)


def _is_migration_path(changed_path: str) -> bool:
    return (
        changed_path.startswith(("backend/migrations/", AUTH_PACKAGE_FOLDER))
        or changed_path in MIGRATION_FILES
    )


def _is_image_path(changed_path: str) -> bool:
    return (
        changed_path in IMAGE_FILES
        or changed_path in IMAGE_TESTS
        or changed_path.startswith("scripts/tests/fixtures/vulnerable-image/")
    )


def _jobs_for_checked_document(changed_path: str) -> frozenset[str] | None:
    """The jobs of a document that a check reads, or None for any other path."""
    if changed_path in TESTED_DOCUMENTS:
        return TESTED_DOCUMENT_JOBS
    if changed_path == PARITY_PAGE:
        return frozenset({"lint"})
    if changed_path == README_FILE or changed_path.startswith(README_PICTURES_FOLDER):
        return README_JOBS
    return None


def _jobs_for_path(changed_path: str) -> frozenset[str]:
    # A document under `contract/` is not a plain document: this goes before the rule for documents.
    if changed_path.startswith(SCHEMA_SNAPSHOT_PATHS):
        return (
            CONTRACT_JOBS | {"database"} if changed_path.startswith("contract/") else BACKEND_JOBS
        )
    if changed_path.startswith(CONTRACT_PATHS):
        return CONTRACT_JOBS
    checked_document_jobs = _jobs_for_checked_document(changed_path)
    if checked_document_jobs is not None:
        return checked_document_jobs
    # Documents are named here, so the safe default below does not cover them. The checks
    # that read documents run where every pull request passes: record numbers in the final
    # check of this workflow, the report format in `pr-checks.yml`. A planned job that
    # reads documents goes in `EVERY_CHANGE_JOBS`, as the security job does, or changes
    # this rule when it is added.
    if (
        changed_path.startswith("docs/")
        or changed_path.endswith(".md")
        or changed_path == "LICENSE"
    ):
        return NO_JOBS
    if changed_path == CI_WORKFLOW:
        return ALL_JOBS
    if changed_path == RENOVATE_CONFIGURATION:
        return RENOVATE_JOBS
    if _is_image_path(changed_path):
        return IMAGE_JOBS | CHECKS_JOBS | CONFORMANCE_JOBS
    if changed_path.startswith(".github/"):
        return WORKFLOW_JOBS
    return _jobs_for_service_path(changed_path)


def _jobs_for_service_path(changed_path: str) -> frozenset[str]:
    """The services, the stack of the end-to-end suite, and the tests that read their files."""
    if changed_path.startswith(STORAGE_SERVICE_PATHS):
        return SERVICES_JOBS | STORAGE_JOBS
    if changed_path == COMPOSE_FILE:
        return SERVICES_JOBS | IMAGE_JOBS | CLEAN_START_JOBS | STORAGE_JOBS
    if changed_path.startswith(IMAGE_SERVICE_PATHS):
        return SERVICES_JOBS | IMAGE_JOBS | CLEAN_START_JOBS
    if changed_path in IMAGE_TEST_SUPPORT:
        return SERVICES_JOBS | IMAGE_JOBS | CHECKS_JOBS
    if changed_path in SERVICES_TESTS:
        return SERVICES_JOBS | CHECKS_JOBS
    if changed_path.startswith((E2E_STACK_FOLDER, E2E_SUITE_FOLDER)):
        return E2E_STACK_JOBS if changed_path.startswith(E2E_STACK_FOLDER) else CHECKS_JOBS
    if changed_path.startswith(OIDC_PROVIDER_FOLDER):
        return SERVICES_JOBS | CLEAN_START_JOBS | CONFORMANCE_JOBS
    if changed_path.startswith("infra/") or changed_path in SERVICES_FILES:
        return SERVICES_JOBS | CLEAN_START_JOBS
    return _jobs_for_code_path(changed_path)


def _jobs_for_migration(changed_path: str) -> frozenset[str]:
    if changed_path.startswith(("backend/", AUTH_PACKAGE_FOLDER)):
        return MIGRATION_JOBS | {"image"} | CLEAN_START_JOBS | CONFORMANCE_JOBS
    return MIGRATION_JOBS


def _jobs_for_code_path(changed_path: str) -> frozenset[str]:
    if _is_migration_path(changed_path):
        return _jobs_for_migration(changed_path)
    if changed_path.startswith(BACKEND_TESTS_FOLDER):
        return BACKEND_JOBS | STORAGE_JOBS
    if changed_path.startswith("backend/"):
        return BACKEND_JOBS | STORAGE_JOBS | {"image"} | CLEAN_START_JOBS | CONFORMANCE_JOBS
    if changed_path.startswith(RUST_FOLDER):
        # The unit tests compare its versions and its accepted licenses with the repository's, and
        # check its release flags.
        return RUST_JOBS | {"unit"}
    if changed_path.startswith("frontend/") or changed_path.startswith(WORKSPACE_PATHS):
        return FRONTEND_JOBS
    if changed_path == GAPS_READER:
        return BACKEND_JOBS | CONFORMANCE_JOBS
    if changed_path in CONFORMANCE_DRIVER_FILES:
        return CHECKS_JOBS | CONFORMANCE_JOBS
    if changed_path in CLEAN_START_FILES:
        return CHECKS_JOBS | CLEAN_START_JOBS
    if changed_path.startswith("scripts/") or changed_path in CHECKS_CONFIGURATION_FILES:
        return CHECKS_JOBS
    return ALL_JOBS


def main(arguments: list[str], changed_paths_text: str, repository_root: Path) -> int:
    """Append `jobs=<JSON list>` to the output file GitHub gives the step.

    `arguments` holds that file's path; `changed_paths_text` holds the changed paths as
    `git diff --name-only -z` prints them, each ended by a NUL character. `repository_root` is
    the checkout, whose folders say which backends are there.
    """
    changed_paths = [path for path in changed_paths_text.split("\0") if path]
    if not changed_paths:
        # A pull request always changes a path: an empty list means the list was not made.
        sys.stderr.write("ci plan: no changed path was given, so no job can be planned.\n")
        return 1
    present_folders = {
        folder for folder in JOBS_OF_ONE_BACKEND if (repository_root / folder).is_dir()
    }
    jobs = sorted(
        jobs_without_absent_backends(jobs_for_changed_paths(changed_paths), present_folders)
    )
    with Path(arguments[0]).open("a", encoding="utf-8") as output_file:
        output_file.write(f"jobs={json.dumps(jobs)}\n")
    sys.stdout.write(
        f"{len(changed_paths)} changed paths, jobs to run: {', '.join(jobs) or 'none'}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin.read(), Path.cwd()))
