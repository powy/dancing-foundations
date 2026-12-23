"""The fuzzing run of the API document and the workflow that starts it (ADR-0124 kind C, CTR-R32).

The first group reads the files and needs nothing running. The second, marked `fuzzing`, starts the
conformance stack on the image that `mise run build:image` made and runs Schemathesis in its
container against it: it runs with `mise run fuzz:api`, never with the unit tests.
"""

import re
import subprocess
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_conformance_stack import ConformanceStack
from workflows import read_workflow

from repo_checks import ci_plan

OVERRIDE_FILE = "infra/e2e/fuzzing.yml"
WORKFLOW_FILE = ".github/workflows/fuzzing.yml"
REPORT_FOLDER = "fuzzing-reports"


class FuzzingStack(ConformanceStack):
    files: tuple[str, ...] = (*ConformanceStack.files, OVERRIDE_FILE)

    def compose(self, *arguments: str, **options: Any) -> subprocess.CompletedProcess[str]:
        # A container of a profile that is not active is not removed by `down`.
        if arguments and arguments[0] == "down":
            arguments = ("--profile", "fuzzing", *arguments)
        return super().compose(*arguments, **options)


@pytest.fixture
def override(repository_root: Path) -> dict[str, Any]:
    document = yaml.safe_load((repository_root / OVERRIDE_FILE).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


# --- The files -----------------------------------------------------------------------


@pytest.mark.req("CTR-R32")
def test_schemathesis_runs_from_its_image_in_the_network_of_the_proxy(
    override: dict[str, Any],
) -> None:
    fuzzer = override["services"]["schemathesis"]

    # A version, as ADR-0124 names it, never a moving tag.
    assert re.fullmatch(r"schemathesis/schemathesis:\d+\.\d+\.\d+", fuzzer["image"])
    assert fuzzer["network_mode"] == "service:proxy"
    # In a profile of its own: `up --wait` never starts it.
    assert fuzzer["profiles"] == ["fuzzing"]
    assert fuzzer["depends_on"]["proxy"] == {"condition": "service_healthy"}
    # It reads the contract folder and writes its reports only.
    assert "../../contract:/work/contract:ro" in fuzzer["volumes"]


@pytest.mark.req("CTR-R32")
def test_it_reads_the_committed_document_and_asserts_no_server_error_and_valid_responses(
    override: dict[str, Any],
) -> None:
    command = override["services"]["schemathesis"]["command"]

    assert command[:2] == ["run", "/work/contract/openapi.json"]
    assert "--url=https://localhost" in command
    assert "--header=Origin: https://localhost" in command
    assert "--header=X-CSRF-Protection: 1" in command
    checks = next(a for a in command if a.startswith("--checks=")).removeprefix("--checks=")
    assert {"not_a_server_error", "response_schema_conformance", "status_code_conformance"} <= set(
        checks.split(",")
    )


@pytest.mark.req("CTR-R32")
def test_the_task_runs_the_marked_test_and_the_reports_are_not_committed(
    repository_root: Path,
) -> None:
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]
    ignored = (repository_root / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert tasks["fuzz:api"]["depends"] == ["build:image"]
    assert "pytest -m fuzzing" in tasks["fuzz:api"]["run"]
    assert f"{REPORT_FOLDER}/" in ignored


@pytest.mark.req("CTR-R32")
def test_the_workflow_runs_nightly_and_on_a_change_to_the_contract(repository_root: Path) -> None:
    workflow = read_workflow(repository_root / WORKFLOW_FILE)
    triggers = workflow[True]

    assert triggers["schedule"]
    # The contract, and the files that make the run: the stack, the workflow and the test.
    assert {
        "contract/**",
        OVERRIDE_FILE,
        WORKFLOW_FILE,
        "scripts/tests/test_fuzzing_stack.py",
    } <= set(triggers["pull_request"]["paths"])
    assert "workflow_dispatch" in triggers
    steps = workflow["jobs"]["fuzzing"]["steps"]
    assert [step["run"] for step in steps if "run" in step] == ["mise run fuzz:api"]


@pytest.mark.req("CTR-R32")
def test_the_fuzzing_is_never_part_of_the_pull_request_check(repository_root: Path) -> None:
    ci = read_workflow(repository_root / ".github/workflows/ci.yml")
    workflow = read_workflow(repository_root / WORKFLOW_FILE)

    # Reported on its own, never in the aggregate check the merge rules require.
    assert "fuzzing" not in ci["jobs"]
    assert "fuzzing" not in ci["jobs"]["checks"]["needs"]
    assert "fuzzing" not in ci_plan.ALL_JOBS
    assert "checks" not in workflow["jobs"]


# --- The real stack ------------------------------------------------------------------


@pytest.fixture(scope="module")
def stack(repository_root: Path, request: pytest.FixtureRequest) -> Iterator[FuzzingStack]:
    running = FuzzingStack(repository_root)
    # The folder is made by the caller, so the container's account can write in it.
    (repository_root / REPORT_FOLDER).mkdir(exist_ok=True)
    running.compose("down", "--volumes", "--remove-orphans", check=False)
    try:
        # The proxy starts the second process and the provider's too; the suite's container is left out.
        running.compose("up", "--detach", "--wait", "proxy", "api", "worker", capture=False)
        yield running
    finally:
        if request.session.testsfailed:
            running.compose("logs", "--no-color", check=False, capture=False)
        running.compose("down", "--volumes", "--remove-orphans", check=False)


@pytest.mark.req("CTR-R32")
@pytest.mark.fuzzing
def test_no_generated_request_makes_the_server_fail_or_breaks_the_document(
    stack: FuzzingStack,
) -> None:
    # The output is Schemathesis's own, live: its report is what a finding is read from.
    result: subprocess.CompletedProcess[str] = stack.compose(
        "run", "--rm", "schemathesis", capture=False, check=False, timeout=1500
    )

    assert result.returncode == 0
