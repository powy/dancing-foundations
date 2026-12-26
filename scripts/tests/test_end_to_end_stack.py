"""The end-to-end stack: the production image behind an HTTPS proxy, and the suite that runs on it
(ADR-0034, ADR-0082, ADR-0101).

The first group reads the files and needs nothing running. The second, marked `e2e`, builds on
the image that `mise run build:image` made, starts the real stack with Docker Compose and runs
Playwright's official container against it: it runs with `mise run e2e`, not with the unit tests.
"""

import ipaddress
import json
import os
import re
import shutil
import subprocess
import time
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from workflows import read_workflow, workflow_files

from repo_checks import ci_plan

COMPOSE_FILE = "infra/e2e/docker-compose.yml"
MAIL_FILE = "infra/e2e/mail.yml"
PROVIDER_FILE = "infra/e2e/oidc.yml"
DOCKER = shutil.which("docker") or "docker"
VARIABLE = re.compile(r"\$\{(?P<name>[A-Z0-9_]+)(?::-(?P<default>[^}]*))?\}")
DEFAULT_IMAGE = "dancing-app:local"
IMAGE_NAME = os.environ.get("IMAGE", DEFAULT_IMAGE)


@pytest.fixture
def compose(repository_root: Path) -> dict[str, Any]:
    document = yaml.safe_load((repository_root / COMPOSE_FILE).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def default_of(name: str, repository_root: Path) -> str:
    """Return the default the Compose file gives the variable `name`."""
    text = (repository_root / COMPOSE_FILE).read_text(encoding="utf-8")
    defaults = {match["name"]: match["default"] for match in VARIABLE.finditer(text)}
    assert defaults[name] is not None, name
    return str(defaults[name])


def read_environment_example(repository_root: Path) -> dict[str, str]:
    lines = (repository_root / ".env.example").read_text(encoding="utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if line.strip() and not line.startswith("#")]
    return {name: value for name, value in pairs}


# --- The files -----------------------------------------------------------------------


def test_the_stack_runs_the_application_behind_a_proxy_with_a_database_and_the_suite(
    compose: dict[str, Any],
) -> None:
    assert set(compose["services"]) == {
        "postgres",
        "migrate",
        "api",
        "worker",
        "storage",
        "proxy",
        "playwright",
    }


def test_the_worker_is_the_image_of_the_api_run_after_the_migration_with_its_settings(
    compose: dict[str, Any],
) -> None:
    worker = compose["services"]["worker"]
    api = compose["services"]["api"]
    assert worker["image"] == api["image"]
    assert worker["command"] == ["python", "-m", "app.worker"]
    # The application's role, the same URL as the API's, the public address (it writes the
    # confirmation of an account's deletion), the API's storage (it generates the data exports the
    # API serves) and no setting that changes the environment: the worker runs as production does
    # (ADR-0034).
    assert worker["environment"] == {
        "APP_DATABASE_URL": api["environment"]["APP_DATABASE_URL"],
        "APP_PUBLIC_URL": api["environment"]["APP_PUBLIC_URL"],
        "APP_STORAGE_DIRECTORY": api["environment"]["APP_STORAGE_DIRECTORY"],
        "APP_STORAGE_SIGNING_SECRET": api["environment"]["APP_STORAGE_SIGNING_SECRET"],
    }
    assert worker["depends_on"] == {
        "migrate": {"condition": "service_completed_successfully"},
        "storage": {"condition": "service_completed_successfully"},
    }
    # One volume, the same folder, in both: the worker's archive is what the API downloads.
    assert worker["volumes"] == api["volumes"]
    assert "ports" not in worker


def test_the_mail_file_adds_mailpit_for_the_worker_and_the_suite(
    repository_root: Path,
) -> None:
    mail = yaml.safe_load((repository_root / MAIL_FILE).read_text(encoding="utf-8"))
    services = mail["services"]
    development = yaml.safe_load(
        (repository_root / "infra/docker-compose.yml").read_text(encoding="utf-8")
    )

    # The same image as the development services, with no published port.
    assert services["mailpit"]["image"] == development["services"]["mailpit"]["image"]
    assert "ports" not in services["mailpit"]
    # Only the worker runs as development, since production refuses plain SMTP; the API keeps
    # its production settings and is not changed here.
    assert services["worker"]["environment"] == {
        "APP_ENVIRONMENT": "development",
        "APP_EMAIL_SMTP_HOST": "mailpit",
    }
    assert "api" not in services
    assert services["playwright"]["environment"]["MAILPIT_URL"] == "http://mailpit:8025"
    for name in ("worker", "playwright"):
        assert services[name]["depends_on"] == {"mailpit": {"condition": "service_healthy"}}


def test_the_provider_file_adds_a_process_that_signs_in_through_the_mock_provider(
    repository_root: Path,
) -> None:
    provider = yaml.safe_load((repository_root / PROVIDER_FILE).read_text(encoding="utf-8"))
    services = provider["services"]
    development = yaml.safe_load(
        (repository_root / "infra/docker-compose.yml").read_text(encoding="utf-8")
    )
    caddyfile = (repository_root / "infra/e2e/Caddyfile.oidc").read_text(encoding="utf-8")
    base_caddyfile = (repository_root / "infra/e2e/Caddyfile").read_text(encoding="utf-8")
    base_site = base_caddyfile[base_caddyfile.index("localhost {") :]

    # The same image as the development services, with no published port.
    assert services["oidc"]["image"] == development["services"]["oidc"]["image"]
    assert not any("ports" in service for service in services.values())
    # The application under test keeps its production settings: only the added process runs as
    # development, since production refuses an `http` issuer.
    assert set(services) == {"oidc", "api-oidc", "proxy", "playwright"}
    assert services["api-oidc"]["environment"]["APP_ENVIRONMENT"] == "development"
    # A sign-up is a recent proof of identity: it must grow old within a test.
    assert services["api-oidc"]["environment"]["APP_REAUTHENTICATION_MAX_AGE_SECONDS"] == "5"
    # The proxy serves the application as before, and the added process at the address the
    # suite and the process are told.
    assert base_site in caddyfile
    assert "localhost:8445 {\n\ttls internal\n\treverse_proxy api-oidc:8000\n}" in caddyfile
    assert services["api-oidc"]["environment"]["APP_PUBLIC_URL"] == "https://localhost:8445"
    assert services["playwright"]["environment"]["E2E_PROVIDER_URL"] == "https://localhost:8445"


def test_the_stack_opens_no_port_on_the_machine(compose: dict[str, Any]) -> None:
    # The suite reaches the proxy from the inside, so no port can clash with another copy.
    for name, service in compose["services"].items():
        assert "ports" not in service, name


def test_the_project_name_and_the_network_come_from_configuration(
    compose: dict[str, Any], repository_root: Path
) -> None:
    assert VARIABLE.fullmatch(compose["name"])
    configuration = compose["networks"]["default"]["ipam"]["config"][0]
    for value in configuration.values():
        assert VARIABLE.fullmatch(value), value
    assert VARIABLE.search(compose["services"]["postgres"]["image"])
    assert default_of("IMAGE", repository_root) == DEFAULT_IMAGE


def test_the_defaults_of_the_compose_file_are_those_of_the_example_environment(
    repository_root: Path,
) -> None:
    text = (repository_root / COMPOSE_FILE).read_text(encoding="utf-8")
    example = read_environment_example(repository_root)
    defaults: dict[str, set[str | None]] = {}
    for match in VARIABLE.finditer(text):
        defaults.setdefault(match["name"], set()).add(match["default"])
    # `CI` is the caller's: it has no default worth documenting, and is empty outside CI.
    defaults.pop("CI")
    # The suite's account is the caller's own, and is set by the task that runs it.
    for caller_value in ("E2E_UID", "E2E_GID"):
        defaults.pop(caller_value)
    assert defaults.keys() <= example.keys()
    assert {name: {example[name]} for name in defaults} == defaults


def test_the_application_runs_with_its_production_settings(compose: dict[str, Any]) -> None:
    environment = compose["services"]["api"]["environment"]
    # No environment given means production (`Settings`); a value here would change it.
    assert "APP_ENVIRONMENT" not in environment
    assert not any(name.startswith("FLAG_") for name in environment)
    # The image under test is the one `build:image` made, and the one that migrates.
    assert compose["services"]["api"]["image"] == compose["services"]["migrate"]["image"]
    assert "dancing-app:local" in compose["services"]["api"]["image"]
    # The application connects as its own role; the owner's URL belongs to the release step.
    assert "APP_DATABASE_URL" in environment
    assert "APP_MIGRATION_DATABASE_URL" not in environment
    assert "APP_MIGRATION_DATABASE_URL" in compose["services"]["migrate"]["environment"]


def test_the_application_trusts_forwarded_information_from_the_proxy_address_only(
    compose: dict[str, Any], repository_root: Path
) -> None:
    trusted = compose["services"]["api"]["environment"]["APP_TRUSTED_PROXY_ADDRESSES"]
    proxy_address = compose["services"]["proxy"]["networks"]["default"]["ipv4_address"]
    assert trusted == proxy_address
    assert VARIABLE.fullmatch(trusted)
    # One address: no wildcard, no network, and not the loopback the application trusts by default.
    address = ipaddress.IPv4Address(default_of("E2E_PROXY_ADDRESS", repository_root))
    assert not address.is_loopback


def test_the_proxy_has_an_address_of_the_subnet_that_no_other_container_receives(
    repository_root: Path,
) -> None:
    subnet = ipaddress.IPv4Network(default_of("E2E_SUBNET", repository_root))
    dynamic_range = ipaddress.IPv4Network(default_of("E2E_DYNAMIC_RANGE", repository_root))
    proxy_address = ipaddress.IPv4Address(default_of("E2E_PROXY_ADDRESS", repository_root))
    assert dynamic_range.subnet_of(subnet)
    assert proxy_address in subnet
    assert proxy_address not in dynamic_range
    # The gateway is the first address, and the first of the subnet is not a host.
    assert proxy_address > subnet[1]


def test_the_proxy_makes_its_own_certificate_and_forwards_to_the_application(
    repository_root: Path,
) -> None:
    caddyfile = (repository_root / "infra/e2e/Caddyfile").read_text(encoding="utf-8")
    directives = [
        line.strip() for line in caddyfile.splitlines() if not line.strip().startswith("#")
    ]
    assert "localhost {" in directives
    assert "tls internal" in directives
    assert "reverse_proxy api:8000" in directives
    # The private authority's certificate is the only one: nothing is fetched from the network.
    assert not any("acme" in line.lower() or "email" in line.lower() for line in directives)


def test_the_proxy_and_the_suite_images_are_pinned_by_version_and_digest(
    compose: dict[str, Any],
) -> None:
    for name in ("proxy", "playwright"):
        assert re.fullmatch(
            r"[\w./-]+:v?\d+(\.\d+)*(-[a-z]+)*@sha256:[0-9a-f]{64}",
            compose["services"][name]["image"],
        ), name


def test_the_suite_runs_in_the_official_image_of_the_version_of_its_package(
    compose: dict[str, Any], repository_root: Path
) -> None:
    package = json.loads((repository_root / "e2e/package.json").read_text(encoding="utf-8"))
    version = package["devDependencies"]["@playwright/test"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), "an exact version, as everywhere (ADR-0028)"
    image = compose["services"]["playwright"]["image"]
    assert image.startswith(f"mcr.microsoft.com/playwright:v{version}-"), image
    lockfile = (repository_root / "pnpm-lock.yaml").read_text(encoding="utf-8")
    assert (
        f"'@playwright/test':\n        specifier: {version}\n        version: {version}" in lockfile
    )


def test_the_suite_shares_the_network_of_the_proxy_so_the_address_is_https_localhost(
    compose: dict[str, Any], repository_root: Path
) -> None:
    playwright = compose["services"]["playwright"]
    assert playwright["network_mode"] == "service:proxy"
    # Only `docker compose run` starts it: `up --wait` would wait for a suite that ends.
    assert playwright["profiles"] == ["suite"]
    configuration = (repository_root / "e2e/playwright.config.ts").read_text(encoding="utf-8")
    assert '?? "https://localhost"' in configuration
    # The proxy's authority is private: the test accepts it, nothing is installed (ADR-0082).
    assert "ignoreHTTPSErrors: true" in configuration


def test_the_smoke_test_runs_in_chromium_and_the_cookie_test_in_the_three_browsers(
    repository_root: Path,
) -> None:
    configuration = (repository_root / "e2e/playwright.config.ts").read_text(encoding="utf-8")
    assert re.findall(r'name: "(\w+)"', configuration) == ["chromium", "firefox", "webkit"]
    # The other two browsers run the cookie test only (ADR-0101, ADR-0082).
    assert (
        re.findall(r"testMatch: SESSION_COOKIE_TEST", configuration)
        == ["testMatch: SESSION_COOKIE_TEST"] * 2
    )
    assert sorted(
        path.name for path in (repository_root / "e2e/tests").iterdir() if path.is_file()
    ) == [
        "account-deletion.spec.ts",
        "account-settings.spec.ts",
        "data-export.spec.ts",
        "item-attachments.spec.ts",
        "items-concurrency.spec.ts",
        "items-pages.spec.ts",
        "main-page.spec.ts",
        "organization-members.spec.ts",
        "organization.spec.ts",
        "password-reset.spec.ts",
        "reauthentication-code.spec.ts",
        "session-cookie.spec.ts",
        "sign-up.spec.ts",
        "smoke.spec.ts",
    ]
    # An `only` left in a test would silently skip the others; the suite refuses it.
    assert "forbidOnly: true" in configuration


def test_the_task_builds_the_image_and_runs_the_stack_tests(repository_root: Path) -> None:
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]
    assert tasks["e2e"]["depends"] == ["build:image", "web:install"]
    assert "pytest -m e2e" in tasks["e2e"]["run"]
    assert "--frozen-lockfile" in tasks["web:install"]["run"]


# --- The queue ----------------------------------------------------------------------

END_TO_END_WORKFLOW = ".github/workflows/end-to-end.yml"
QUEUE_DRAFT = (
    "${{ startsWith(github.head_ref, 'mergify/merge-queue/')"
    " && github.event.pull_request.user.login == 'mergify[bot]'"
    " && github.event.pull_request.head.repo.full_name == github.repository }}"
)


@pytest.fixture
def workflow(repository_root: Path) -> dict[Any, Any]:
    return read_workflow(repository_root / END_TO_END_WORKFLOW)


def test_the_suite_runs_on_the_drafts_of_the_queue_and_on_no_other_pull_request(
    workflow: dict[Any, Any],
) -> None:
    # Skipped, the check shows as skipped on an ordinary pull request. The condition is the
    # one of the text check: a branch name alone proves nothing, anyone chooses theirs.
    assert list(workflow["jobs"]) == ["end-to-end"]
    assert workflow["jobs"]["end-to-end"]["if"] == QUEUE_DRAFT
    assert list(workflow[True]) == ["pull_request"], "the key `on` is read as true by YAML"


def test_the_condition_is_the_one_the_text_check_uses(repository_root: Path) -> None:
    text_check = read_workflow(repository_root / ".github/workflows/pr-checks.yml")["jobs"][
        "pr-text"
    ]
    assert text_check["env"]["QUEUE_DRAFT"] == QUEUE_DRAFT


def test_the_job_is_named_as_the_queue_asks_for_it(
    workflow: dict[Any, Any], repository_root: Path
) -> None:
    assert workflow["jobs"]["end-to-end"]["name"] == "end-to-end"
    rules = yaml.safe_load((repository_root / ".mergify.yml").read_text(encoding="utf-8"))
    rule = rules["queue_rules"][0]
    assert "check-success = end-to-end" in rule["merge_conditions"]
    # Before the queue the check cannot pass: asking for it at entry would block every pull request.
    assert "check-success = end-to-end" not in rule["queue_conditions"]


def test_the_final_check_of_a_pull_request_does_not_wait_for_the_suite(
    repository_root: Path,
) -> None:
    ci = read_workflow(repository_root / ".github/workflows/ci.yml")
    assert "end-to-end" not in ci["jobs"]["checks"]["needs"]
    assert "end-to-end" not in ci_plan.ALL_JOBS


def test_the_suite_runs_with_the_task_of_the_project_and_keeps_traces_of_a_failure(
    workflow: dict[Any, Any],
) -> None:
    steps = workflow["jobs"]["end-to-end"]["steps"]
    assert [step["run"] for step in steps if "run" in step] == ["mise run e2e"]
    kept = [
        step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert [step["if"] for step in kept] == ["${{ failure() }}"]
    assert kept[0]["with"]["path"] == "e2e/test-results"


# --- The real stack ------------------------------------------------------------------


class Stack:
    # The Compose files, merged in this order; a variant of the stack adds its own after these.
    files: tuple[str, ...] = (COMPOSE_FILE,)

    def __init__(self, repository_root: Path) -> None:
        self.root = repository_root
        self.environment = {
            **os.environ,
            "E2E_UID": str(os.getuid()),
            "E2E_GID": str(os.getgid()),
            "IMAGE": IMAGE_NAME,
        }
        # The variable of the development services would win over the project's own name, and
        # the cleanup would then remove those services (`.env` sets it for every task).
        self.environment["COMPOSE_PROJECT_NAME"] = self.environment.get(
            "E2E_PROJECT_NAME", default_of("E2E_PROJECT_NAME", repository_root)
        )

    def compose(
        self, *arguments: str, check: bool = True, timeout: int = 600, capture: bool = True
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - the arguments are built in this file
            [DOCKER, "compose", *(a for f in self.files for a in ("--file", f)), *arguments],
            cwd=self.root, env=self.environment, capture_output=capture, text=True,
            check=check, timeout=timeout,
        )  # fmt: skip


class SuiteStack(Stack):
    """The stack the suite runs on: the base file, Mailpit and the identity provider."""

    files = (COMPOSE_FILE, MAIL_FILE, PROVIDER_FILE)


@pytest.fixture(scope="module")
def stack(repository_root: Path, request: pytest.FixtureRequest) -> Iterator[Stack]:
    running = SuiteStack(repository_root)
    # A stack a former run left behind (a killed process) would hold the network's address.
    running.compose("down", "--volumes", "--remove-orphans", check=False)
    try:
        # What a container said stays on the screen when the stack does not start.
        running.compose("up", "--detach", "--wait", capture=False)
        yield running
    finally:
        if request.session.testsfailed:
            # What each container said is what a failure is read from.
            running.compose("logs", "--no-color", check=False, capture=False)
        running.compose("down", "--volumes", "--remove-orphans", check=False)


@pytest.mark.e2e
def test_the_suite_passes_against_the_stack(stack: Stack) -> None:
    # The output is Playwright's own, live: its report is what a failure is read from.
    result = stack.compose("run", "--rm", "playwright", capture=False, check=False)

    assert result.returncode == 0


@pytest.mark.e2e
def test_the_worker_passed_its_start_checks_and_is_waiting_for_jobs(stack: Stack) -> None:
    # The container runs before its start checks end: wait for the library's first line.
    deadline = time.monotonic() + 30
    logs = ""
    while "Starting worker" not in logs and time.monotonic() < deadline:
        time.sleep(0.5)
        logs = stack.compose("logs", "--no-color", "worker").stdout
    assert "Starting worker" in logs, logs
    containers = stack.compose("ps", "--quiet", "--status", "running", "worker").stdout.split()
    assert len(containers) == 1


@pytest.mark.e2e
def test_the_proxy_has_the_address_the_application_trusts(stack: Stack) -> None:
    containers = stack.compose("ps", "--quiet", "proxy").stdout.split()
    assert len(containers) == 1
    networks = json.loads(
        subprocess.run(  # noqa: S603 - the arguments are built in this file
            [DOCKER, "inspect", "--format", "{{json .NetworkSettings.Networks}}", containers[0]],
            capture_output=True, text=True, check=True, timeout=30,
        ).stdout
    )  # fmt: skip
    assert [network["IPAMConfig"]["IPv4Address"] for network in networks.values()] == [
        stack.environment.get("E2E_PROXY_ADDRESS", "10.89.0.2")
    ]

    # What the running process reads is what uvicorn is given: the one address, in production.
    script = (
        "from app.core.config import load_settings;"
        "from app.main import app;"
        "from app.serve import build_config;"
        "settings = load_settings();"
        "print(settings.environment.value, settings.trusted_proxy_addresses,"
        " build_config(app, settings).forwarded_allow_ips)"
    )
    output = stack.compose("exec", "-T", "api", "python", "-c", script).stdout.split()
    assert output == ["production", *[stack.environment.get("E2E_PROXY_ADDRESS", "10.89.0.2")] * 2]


def test_no_other_job_is_named_as_the_queue_asks_for_the_suite(repository_root: Path) -> None:
    # The queue matches the check by its name: another job of that name could pass in its place.
    workflows_with_the_name = [
        workflow_file.name
        for workflow_file in workflow_files(repository_root)
        for job_name, job in read_workflow(workflow_file)["jobs"].items()
        if "end-to-end" in {job_name, job.get("name")}
    ]
    assert workflows_with_the_name == ["end-to-end.yml"]


def test_the_stack_never_takes_the_name_of_the_development_services(
    repository_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "dancing")
    monkeypatch.delenv("E2E_PROJECT_NAME", raising=False)

    assert Stack(repository_root).environment["COMPOSE_PROJECT_NAME"] == "dancing-e2e"
