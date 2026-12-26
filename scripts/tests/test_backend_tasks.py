"""`BACKEND` chooses the backend the tasks act on, and a removed backend stops no task (ADR-0123).

The real `mise.toml` runs in a temporary folder, where each tool it calls (uv, pnpm, Docker) is
replaced by a script that only writes down how it was called.
"""

import os
import re
import shlex
import shutil
import tomllib
from pathlib import Path
from typing import Protocol

import pytest
from temporary_repository import TemporaryRepository

RECORDED_TOOLS = ("uv", "pnpm", "docker", "lefthook", "osv-scanner", "zizmor")
CALLS_FILE = "calls.txt"
ENVIRONMENTS_FILE = "environments.txt"
# It writes down its call, and what the application reads of the environment in development (without
# it, the application assumes production); then it fails for FastAPI's calls when a test asks for it.
RECORDING_TOOL = """#!/bin/sh
echo "{tool} $*" >> {folder}/{calls_file}
echo "$APP_ENVIRONMENT $APP_SESSION_COOKIE_NAME $APP_SESSION_COOKIE_SECURE: $*" \\
  >> {folder}/{environments_file}
case "$FASTAPI_FAILS $*" in "yes "*"--directory backend"*) exit 1 ;; esac
"""
FASTAPI_FOLDERS = ("backend", "packages/auth")
# The tasks that act on the chosen backend, and the call each makes for FastAPI. `e2e`,
# `conformance`, `fuzz:api` and `test:image` depend on `build:image`; `dev` has a test of its own.
FASTAPI_CALLS = {
    "setup": "uv sync --locked --directory backend",
    "migrate": "uv run --locked --directory backend alembic upgrade heads",
    "seed": "uv run --locked --directory backend python -m app.seed",
    "dev:api": "uv run --locked --directory backend fastapi dev",
    "dev:worker": "uv run --locked --directory backend python -m app.worker",
    "build:image": "docker build --file infra/Dockerfile",
}
# The checks that import or compare FastAPI's own code read it without naming its folder.
READS_FASTAPI = re.compile(
    r"directory backend|=backend/|packages/auth|repo_checks\.(contract|flag_cleanup|problem_codes) "
)
FASTAPI_CHECKS = {
    "lint": (
        "--directory backend lint-imports",
        "repo_checks.flag_cleanup .",
        "repo_checks.contract check",
        "repo_checks.problem_codes check",
    ),
    "typecheck": ("--directory backend mypy", "--directory packages/auth mypy"),
    "test:unit": ("--directory backend pytest", "--directory packages/auth pytest"),
}
VARIABLES_OF_THE_TASKS = (
    "BACKEND",
    "IMAGE",
    "APP_ENVIRONMENT",
    "APP_SESSION_COOKIE_NAME",
    "APP_SESSION_COOKIE_SECURE",
)


class MakeCheckout(Protocol):
    def __call__(
        self, *, backend: str | None = None, extra_tasks: str = ""
    ) -> TemporaryRepository: ...


def calls_of(checkout: TemporaryRepository) -> list[str]:
    calls_file = checkout.folder / CALLS_FILE
    return calls_file.read_text(encoding="utf-8").splitlines() if calls_file.exists() else []


def calls_fastapi(checkout: TemporaryRepository) -> bool:
    return any(
        call.startswith(tuple(FASTAPI_CALLS.values())) or READS_FASTAPI.search(call)
        for call in calls_of(checkout)
    )


@pytest.fixture
def make_checkout(repository_root: Path, tmp_path: Path) -> MakeCheckout:
    """Return what makes a folder with the project's tasks, whose tools only record their calls."""

    def make(*, backend: str | None = None, extra_tasks: str = "") -> TemporaryRepository:
        folder = tmp_path / "checkout"
        tools_folder = tmp_path / "tools"
        tools_folder.mkdir()
        for tool in RECORDED_TOOLS:
            script = tools_folder / tool
            script.write_text(
                RECORDING_TOOL.format(
                    tool=tool,
                    folder=shlex.quote(str(folder)),
                    calls_file=CALLS_FILE,
                    environments_file=ENVIRONMENTS_FILE,
                ),
                encoding="utf-8",
            )
            script.chmod(0o755)
        mise = (repository_root / "mise.toml").read_text(encoding="utf-8")
        # A caller's own values would change what the tasks do.
        inherited = {
            name: value for name, value in os.environ.items() if name not in VARIABLES_OF_THE_TASKS
        }
        environment = inherited | {
            "PATH": f"{tools_folder}{os.pathsep}{os.environ['PATH']}",
            "MISE_TRUSTED_CONFIG_PATHS": str(folder),
            # Without this, mise puts the real tools before the recording ones.
            "MISE_DISABLE_TOOLS": ",".join(tomllib.loads(mise)["tools"]),
        }
        checkout = TemporaryRepository(
            folder, environment | ({"BACKEND": backend} if backend else {})
        )
        checkout.write("mise.toml", mise + extra_tasks)
        for backend_folder in FASTAPI_FOLDERS:
            checkout.write(f"{backend_folder}/uv.lock", "")
            checkout.write(f"{backend_folder}/pyproject.toml", "")
        return checkout

    return make


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize(("task", "fastapi_call"), FASTAPI_CALLS.items())
def test_without_the_setting_a_task_acts_on_fastapi(
    make_checkout: MakeCheckout, task: str, fastapi_call: str
) -> None:
    checkout = make_checkout()

    checkout.succeed("mise", "run", task)

    calls = calls_of(checkout)
    assert any(call.startswith(fastapi_call) for call in calls), calls


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize(
    ("task", "environment"),
    [
        ("seed", "development  "),
        ("dev:api", "development session false"),
        ("dev:worker", "development  "),
    ],
)
def test_the_fastapi_part_of_a_task_keeps_its_development_settings(
    make_checkout: MakeCheckout, task: str, environment: str
) -> None:
    checkout = make_checkout()

    checkout.succeed("mise", "run", task)

    call = FASTAPI_CALLS[task].removeprefix("uv ")
    assert f"{environment}: {call}" in checkout.read(ENVIRONMENTS_FILE)


# `setup` and `dev` run several tasks, so every task of the other backend is declared.
TASKS_OF_NEST = "".join(
    f'\n[tasks."{name}:nest"]\nrun = "docker {name} of nest"\n' for name in FASTAPI_CALLS
)


@pytest.mark.req("CTR-R34")
def test_dev_starts_the_servers_of_the_chosen_backend(make_checkout: MakeCheckout) -> None:
    checkout = make_checkout(backend="nest", extra_tasks=TASKS_OF_NEST)

    checkout.succeed("mise", "run", "dev")

    calls = calls_of(checkout)
    of_nest = {f"docker {task} of nest" for task in ("migrate", "dev:api", "dev:worker")}
    assert of_nest <= set(calls), calls
    assert "pnpm --filter frontend run dev" in calls
    assert not calls_fastapi(checkout)


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("task", FASTAPI_CALLS)
def test_the_setting_sends_a_task_to_the_chosen_backend(
    make_checkout: MakeCheckout, task: str
) -> None:
    checkout = make_checkout(backend="nest", extra_tasks=TASKS_OF_NEST)

    checkout.succeed("mise", "run", task)

    calls = calls_of(checkout)
    assert f"docker {task} of nest" in calls
    if task == "setup":
        assert {"docker migrate of nest", "docker seed of nest"} <= set(calls)
    assert not calls_fastapi(checkout)


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("task", ["dev", "e2e", "conformance"])
def test_a_backend_that_is_not_there_is_refused_and_no_other_takes_its_place(
    make_checkout: MakeCheckout, task: str
) -> None:
    checkout = make_checkout(backend="nest")

    outcome = checkout.run("mise", "run", task)

    assert outcome.exit_code != 0
    assert re.search(r"(migrate|build:image):nest", outcome.output), outcome.output
    assert not calls_fastapi(checkout)


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("task", ["migrate", "seed", "dev:api", "dev:worker"])
def test_the_arguments_of_a_task_reach_the_command_of_the_backend(
    make_checkout: MakeCheckout, task: str
) -> None:
    # Lost, `mise run migrate -- --sql` would migrate instead of printing the SQL.
    checkout = make_checkout()

    checkout.succeed("mise", "run", task, "--", "--sql")

    [call] = [call for call in calls_of(checkout) if call.startswith(FASTAPI_CALLS[task])]
    assert call.endswith("--sql")


@pytest.mark.req("CTR-R34")
def test_seeding_migrates_once(make_checkout: MakeCheckout) -> None:
    checkout = make_checkout()

    checkout.succeed("mise", "run", "seed")

    assert calls_of(checkout).count(FASTAPI_CALLS["migrate"]) == 1


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("value", ["*", "fast*", "nest; docker x"])
def test_a_value_that_is_no_backend_name_matches_no_task(
    make_checkout: MakeCheckout, value: str
) -> None:
    # mise reads `*` in a task's name as a pattern: `migrate:*` would migrate with every backend.
    checkout = make_checkout(backend=value)

    outcome = checkout.run("mise", "run", "migrate")

    assert outcome.exit_code != 0, outcome.output
    assert calls_of(checkout) == []


@pytest.mark.req("CTR-R34")
def test_the_setting_is_read_from_the_environment_file(make_checkout: MakeCheckout) -> None:
    checkout = make_checkout(extra_tasks='\n[tasks."migrate:nest"]\nrun = "docker nest"\n')
    checkout.write(".env", "BACKEND=nest\n")

    checkout.succeed("mise", "run", "migrate")

    assert "docker nest" in calls_of(checkout)


@pytest.mark.req("CTR-R34")
def test_the_environment_file_wins_over_the_command_line(
    make_checkout: MakeCheckout, repository_root: Path
) -> None:
    # As for every value of `.env`; the example file says so, and names the default.
    checkout = make_checkout(backend="nest")
    checkout.write(".env", "BACKEND=fastapi\n")

    checkout.succeed("mise", "run", "migrate")

    assert FASTAPI_CALLS["migrate"] in calls_of(checkout)
    example = (repository_root / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "BACKEND=fastapi" in example


def delete_fastapi_and_run(checkout: TemporaryRepository, task: str) -> list[str]:
    """Delete the FastAPI backend, run the task again and return the calls it then makes."""
    (checkout.folder / CALLS_FILE).unlink()
    for backend_folder in FASTAPI_FOLDERS:
        shutil.rmtree(checkout.folder / backend_folder)
    # Git leaves the ignored files of a deleted folder on a machine: they are not a backend.
    (checkout.folder / "backend" / ".venv").mkdir(parents=True)
    checkout.succeed("mise", "run", task)
    return calls_of(checkout)


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("task", FASTAPI_CHECKS)
def test_a_check_of_the_whole_repository_leaves_out_only_the_removed_backend(
    make_checkout: MakeCheckout, task: str
) -> None:
    checkout = make_checkout()
    checkout.succeed("mise", "run", task)
    calls_with_the_backend = calls_of(checkout)

    calls = delete_fastapi_and_run(checkout, task)

    for check in FASTAPI_CHECKS[task]:
        assert any(check in call for call in calls_with_the_backend), check
    rest = [call for call in calls_with_the_backend if not READS_FASTAPI.search(call)]
    assert rest, "the task ran nothing but the backend's checks"
    assert sorted(calls) == sorted(rest)


@pytest.mark.req("CTR-R34")
def test_the_dependency_scan_leaves_out_only_the_lockfiles_of_the_removed_backend(
    make_checkout: MakeCheckout,
) -> None:
    checkout = make_checkout()
    checkout.succeed("mise", "run", "scan:dependencies")
    [scan_with_the_backend] = calls_of(checkout)

    [scan] = delete_fastapi_and_run(checkout, "scan:dependencies")

    removed = {"--lockfile=backend/uv.lock", "--lockfile=packages/auth/uv.lock"}
    assert removed <= set(scan_with_the_backend.split())
    assert scan.split() == [word for word in scan_with_the_backend.split() if word not in removed]


@pytest.mark.req("CTR-R34")
@pytest.mark.parametrize("task", ["lint", "typecheck", "test:unit"])
def test_a_failure_in_the_backend_fails_the_check_of_the_whole_repository(
    make_checkout: MakeCheckout, task: str
) -> None:
    checkout = make_checkout()
    checkout.environment["FASTAPI_FAILS"] = "yes"

    assert checkout.run("mise", "run", task).exit_code != 0
