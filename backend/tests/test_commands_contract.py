"""`contract/commands.md` against the image and the command line (CTR-R21, ADR-0123 rule 1).

Only what the base has built is in the file, so the test checks that: the executable name is the
one the production image runs, and each command's arguments start a real module or tool. The
whole set is compared with the command line in CTR-S12, when it exists.
"""

import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

EXECUTABLE = re.compile(
    r"^Every image exposes one executable name for its commands: \*\*`(\w+)`\*\*", re.M
)
ROW = re.compile(r"^\| `(\w+(?: [\w-]+)?)` \| `([^`]+)` \|", re.M)


@pytest.fixture
def commands_text(repository_root: Path) -> str:
    return (repository_root / "contract/commands.md").read_text(encoding="utf-8")


def section(text: str, heading: str) -> str:
    """The text under `## heading`, up to the next heading."""
    return text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


def commands_in(text: str, heading: str) -> dict[str, list[str]]:
    return {name: shlex.split(arguments) for name, arguments in ROW.findall(section(text, heading))}


@pytest.mark.req("CTR-R21")
def test_the_executable_is_the_one_the_production_image_runs(
    commands_text: str, repository_root: Path
) -> None:
    match = EXECUTABLE.search(commands_text)
    dockerfile = (repository_root / "infra/Dockerfile").read_text(encoding="utf-8")
    command = re.search(r"^CMD \[\"(\w+)\", ", dockerfile, re.M)

    assert match is not None
    assert command is not None
    assert match.group(1) == command.group(1)


@pytest.mark.req("CTR-R21")
def test_the_process_commands_are_serve_and_worker_and_run_their_modules(
    commands_text: str, repository_root: Path
) -> None:
    process = commands_in(commands_text, "Process commands")
    dockerfile = (repository_root / "infra/Dockerfile").read_text(encoding="utf-8")

    assert set(process) == {"serve", "worker"}
    for arguments in process.values():
        assert arguments[0] == "-m"
        assert importlib.util.find_spec(arguments[1]) is not None
    # The image's own start is the `serve` command.
    assert f'"-m", "{process["serve"][1]}"' in dockerfile


@pytest.mark.req("CTR-R21")
def test_the_required_commands_so_far_are_the_ones_listed_and_migrate_runs(
    commands_text: str,
) -> None:
    required = commands_in(commands_text, "Required commands")

    assert set(required) == {
        "migrate",
        "argon2_benchmark",
        "seed",
        "storage_check",
        "check_configuration",
        "diagnostics",
        "operators create",
        "operators reset",
        "operators totp-code",
    }
    assert required["migrate"] == ["-m", "alembic", "upgrade", "heads"]
    completed = subprocess.run(  # noqa: S603 - this interpreter and the arguments of the file
        [sys.executable, *required["migrate"][:2], "--help"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.req("CTR-R21")
def test_every_row_of_the_tables_says_what_exit_codes_it_has(commands_text: str) -> None:
    rows = [
        line
        for heading in ("Process commands", "Required commands")
        for line in section(commands_text, heading).splitlines()
        if line.startswith("| `")
    ]

    assert len(rows) == 11
    assert all("`0`" in row for row in rows)


@pytest.mark.req("CTR-R21")
def test_the_benchmark_command_prints_the_json_shape_of_the_file(commands_text: str) -> None:
    arguments = commands_in(commands_text, "Required commands")["argon2_benchmark"]
    env = {
        **os.environ,  # noqa: TID251 - the child process needs the whole environment, plus two settings
        "APP_ARGON2_MEMORY_KIB": "64",
        "APP_ARGON2_TIME_COST": "1",
    }
    completed = subprocess.run(  # noqa: S603 - this interpreter and the arguments of the file
        [sys.executable, *arguments, "--concurrent", "2", "--rounds", "1", "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env=env,
    )

    assert completed.returncode == 0, completed.stderr
    document = json.loads(completed.stdout)
    assert set(document) == {"parameters", "concurrent_hashes_allowed_per_process", "results"}
    assert document["parameters"] == {"memory_kib": 64, "time_cost": 1, "parallelism": 1}
    assert [row["hashes"] for row in document["results"]] == [2]
    assert set(document["results"][0]) == {
        "concurrent_hashes",
        "processes",
        "hashes",
        "median_latency_ms",
        "max_latency_ms",
        "peak_memory_mib",
    }


@pytest.mark.req("CTR-R21")
def test_the_benchmark_refuses_no_round_with_a_usage_error(commands_text: str) -> None:
    arguments = commands_in(commands_text, "Required commands")["argon2_benchmark"]
    completed = subprocess.run(  # noqa: S603 - this interpreter and the arguments of the file
        [sys.executable, *arguments, "--rounds", "0"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert completed.returncode == 2
    assert "Traceback" not in completed.stderr


@pytest.mark.req("CTR-R21")
def test_the_configuration_check_prints_the_json_shape_of_the_file_and_fails_a_bare_production(
    commands_text: str,
) -> None:
    arguments = commands_in(commands_text, "Required commands")["check_configuration"]
    env = {key: value for key, value in os.environ.items() if not key.startswith("APP_")}  # noqa: TID251 - the child process needs the environment, minus the application's own settings
    completed = subprocess.run(  # noqa: S603 - this interpreter and the arguments of the file
        [sys.executable, *arguments, "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
    )

    assert completed.returncode == 1, completed.stderr
    document = json.loads(completed.stdout)
    assert set(document) == {"ok", "environment", "checks"}
    assert document["ok"] is False
    assert document["environment"] == "production"
    assert {"name", "status", "detail"} == set(document["checks"][0])
    assert {check["status"] for check in document["checks"]} <= {"ok", "warning", "failed"}


@pytest.mark.req("CTR-R21")
@pytest.mark.parametrize("command", ["operators create", "operators reset"])
def test_a_command_on_an_operator_starts_the_command_line_and_refuses_a_missing_argument(
    commands_text: str, command: str
) -> None:
    arguments = commands_in(commands_text, "Required commands")[command]
    completed = subprocess.run(  # noqa: S603 - this interpreter and the arguments of the file
        [sys.executable, *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert completed.returncode == 2
    assert f"python -m app.operations {command}" in completed.stderr
    assert "--email" in completed.stderr


@pytest.mark.req("CASE-OPS-006")
@pytest.mark.parametrize("environment", ["development", "production"])
def test_the_code_command_needs_no_database_and_never_answers_in_production(
    commands_text: str, environment: str
) -> None:
    arguments = commands_in(commands_text, "Required commands")["operators totp-code"]
    # `--json` goes before the area: after `-m app.operations`.
    with_json = [*arguments[:2], "--json", *arguments[2:]]
    env = {key: value for key, value in os.environ.items() if not key.startswith("APP_")}  # noqa: TID251 - the child process needs the environment, minus the application's own settings
    env |= {
        "APP_ENVIRONMENT": environment,
        "APP_OPERATOR_FIXED_TOTP_SECRET": "TESTTESTTESTTESTTESTTESTTESTTEST",
    }
    completed = subprocess.run(  # noqa: S603 - this interpreter and the arguments of the file
        [sys.executable, *with_json],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
    )

    document = json.loads(completed.stdout)
    if environment == "development":
        assert completed.returncode == 0, completed.stderr
        assert set(document) == {"ok", "code"}
        assert re.fullmatch(r"[0-9]{6}", document["code"])
    else:
        assert completed.returncode == 1
        assert document == {
            "ok": False,
            "error": "the settings are invalid: operator_fixed_totp_secret",
        }


@pytest.mark.req("CTR-R21")
def test_diagnostics_with_no_database_prints_the_json_shape_of_the_file_and_fails(
    commands_text: str,
) -> None:
    arguments = commands_in(commands_text, "Required commands")["diagnostics"]
    env = {key: value for key, value in os.environ.items() if not key.startswith("APP_")}  # noqa: TID251 - the child process needs the environment, minus the application's own settings
    completed = subprocess.run(  # noqa: S603 - this interpreter and the arguments of the file
        [sys.executable, *arguments, "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
    )

    assert completed.returncode == 1, completed.stderr
    document = json.loads(completed.stdout)
    assert set(document) == {"ok", "environment", "checks"}
    assert document["ok"] is False
    assert {"name", "status", "detail", "data"} <= set(document["checks"][0])
    assert {check["name"] for check in document["checks"]} <= {
        "database",
        "migrations",
        "queue",
        "email_outbox",
        "orphan_objects",
        "recent_failures",
    }
