"""The conformance suite and the stack it runs on (ADR-0124, CTR-R24 to CTR-R26).

The first group reads the files and needs nothing running. The second, marked `conformance`,
starts the end-to-end stack on the image that `mise run build:image` made, with the backend's
settings from `contract/conformance.env`, and runs the suite in a container on it: it runs with
`mise run conformance`, not with the unit tests.
"""

import base64
import hmac
import json
import os
import re
import subprocess
import time
import tomllib
from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_end_to_end_stack import COMPOSE_FILE, MAIL_FILE, Stack
from workflows import read_workflow

from repo_checks.conformance_gaps import RefusedGapsError, declared_gaps, skipping_pattern

OVERRIDE_FILE = "infra/e2e/conformance.yml"
ENVIRONMENT_FILE = "contract/conformance.env"
ENGINE_SOCKET = "/var/run/docker.sock"
# The processes of the start-up cases: in a profile, made by `create` and started by the suite.
REFUSED_PROCESSES = ("api-unmigrated", "api-behind", "api-other-project")
CONTROL_PROCESS = "api-refusals-control"
PUBLISHED_KEY_SETTING = "APP_OPERATOR_FIXED_TOTP_SECRET"
PUBLISHED_KEY = "TESTTESTTESTTESTTESTTESTTESTTEST"
IMPORT = re.compile(r"""(?:from|import)\s+["']([^"']+)["']""")
# Cases listed and not yet tested: 003 to 008 need a route that reads a body; 012 needs a route
# that fails on purpose, which no backend has.
PENDING_CASES = {f"CONF-ERR-{number:03d}" for number in (3, 4, 5, 6, 7, 8, 12)}
ALLOWED_PACKAGES = {"vitest", "vitest/config", "ajv/dist/2020.js", "@app/api-client"}


class ConformanceStack(Stack):
    files: tuple[str, ...] = (COMPOSE_FILE, MAIL_FILE, OVERRIDE_FILE)

    def __init__(self, repository_root: Path) -> None:
        super().__init__(repository_root)
        # The suite signals and reads processes of the stack through the engine's socket
        # (`conformance/process/`): its group lets the suite's account open it.
        socket = Path(self.environment.get("CONFORMANCE_ENGINE_SOCKET_HOST", ENGINE_SOCKET))
        self.environment["DOCKER_GID"] = str(socket.stat().st_gid) if socket.exists() else "0"

    def compose(self, *arguments: str, **options: Any) -> subprocess.CompletedProcess[str]:
        # `down` must also remove what the profiles started: the start-up cases' containers, and
        # one of a command that was cut by its time limit.
        if arguments and arguments[0] == "down":
            arguments = ("--profile", "process", "--profile", "operations", *arguments)
        return super().compose(*arguments, **options)

    def prepare_refused_processes(self) -> None:
        """Make the three databases a start is refused on, and the processes started on them."""
        self.compose("run", "--rm", "prepare-refusals", capture=False)
        self.compose("create", *REFUSED_PROCESSES, CONTROL_PROCESS, capture=False)


def cases_left_out(root: Path, environment: Mapping[str, str], today: date) -> frozenset[str]:
    """The cases the backend under test declares as gaps; an expired one is refused (CTR-R36)."""
    return declared_gaps(root, environment.get("BACKEND", "fastapi"), today).cases


def suite_command(cases: frozenset[str]) -> list[str]:
    """What `docker compose run` is given: nothing, so the stack's own command, or the filter."""
    if not cases:
        return []
    return ["node_modules/.bin/vitest", "run", "--testNamePattern", skipping_pattern(cases)]


@pytest.fixture
def override(repository_root: Path) -> dict[str, Any]:
    document = yaml.safe_load((repository_root / OVERRIDE_FILE).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def authenticator_code(secret: bytes, step: int) -> str:
    """RFC 6238's code of a 30-second step, written apart from the code under test."""
    digest = hmac.digest(secret, step.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 0xF
    number = int.from_bytes(digest[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def read_environment_file(repository_root: Path) -> dict[str, str]:
    lines = (repository_root / ENVIRONMENT_FILE).read_text(encoding="utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if line.strip() and not line.startswith("#")]
    return {name: value for name, value in pairs}


# --- The files -----------------------------------------------------------------------


@pytest.mark.req("CTR-R25")
def test_the_backend_starts_from_the_conformance_settings(override: dict[str, Any]) -> None:
    assert override["services"]["api"]["env_file"] == ["../../contract/conformance.env"]


def test_the_settings_are_names_of_the_contract_with_a_value(repository_root: Path) -> None:
    settings = (repository_root / "contract/settings.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"^\| `([A-Z][A-Z0-9_]*)` \|", settings, flags=re.MULTILINE))
    environment = read_environment_file(repository_root)

    assert environment
    for name, value in environment.items():
        assert name in listed or re.fullmatch(r"FLAG_[A-Z0-9_]+", name), name
        assert value == value.strip()
        assert not value.startswith(('"', "'")), name


def test_the_suite_runs_in_the_node_of_the_project_in_the_network_of_the_proxy(
    override: dict[str, Any], repository_root: Path
) -> None:
    suite = override["services"]["conformance"]
    node = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tools"][
        "node"
    ]

    assert suite["image"] == f"node:{node}-slim"
    assert suite["network_mode"] == "service:proxy"
    assert suite["profiles"] == ["suite"]
    # Addresses only: the suite is told where the application is, and has no database address.
    assert suite["environment"]["CONFORMANCE_BASE_URL"] == "https://localhost"
    assert not [name for name in suite["environment"] if "DATABASE" in name]
    # The mail catcher's address, for the cases that read the link of an email.
    assert suite["environment"]["MAILPIT_URL"] == "http://mailpit:8025"
    assert suite["depends_on"]["mailpit"] == {"condition": "service_healthy"}


@pytest.mark.req("CTR-R28")
def test_the_stack_has_a_second_process_and_a_process_for_each_issuer_of_the_provider(
    override: dict[str, Any], repository_root: Path
) -> None:
    services = override["services"]
    caddyfile = (repository_root / "infra/e2e/Caddyfile.conformance").read_text(encoding="utf-8")
    sites = dict(
        re.findall(
            r"^localhost:(\d+) \{\n\ttls internal\n\treverse_proxy (\S+):8000", caddyfile, re.M
        )
    )
    environment = services["conformance"]["environment"]
    configured = json.loads((repository_root / "infra/oidc/config.json").read_text("utf-8"))
    issuers = {entry["issuerId"] for entry in configured["tokenCallbacks"]}

    # The proxy serves the files of this stack, and waits for every process behind it.
    assert services["proxy"]["volumes"] == ["./Caddyfile.conformance:/etc/caddy/Caddyfile:ro"]
    assert set(sites.values()) <= set(services["proxy"]["depends_on"])
    # The second process: the application's image and database, on a port of its own.
    assert sites["8444"] == "api-second"
    assert environment["CONFORMANCE_SECOND_URL"] == "https://localhost:8444"
    # The bearer routes are on for the suite and off on this process (CONF-MOBILE-001).
    assert read_environment_file(repository_root)["APP_BEARER_SESSIONS_ENABLED"] == "true"
    assert services["api-second"]["environment"]["APP_BEARER_SESSIONS_ENABLED"] == "false"
    # One process per issuer, each given the issuer's address and its own public address.
    providers = {name: service for name, service in services.items() if name.startswith("api-oidc")}
    assert len(providers) == 5
    for name, service in providers.items():
        port = next(port for port, host in sites.items() if host == name)
        assert service["environment"]["APP_PUBLIC_URL"] == f"https://localhost:{port}"
        issuer = service["environment"]["APP_OIDC_ISSUER"]
        assert issuer.removeprefix("http://oidc:8080/") in issuers
        key = "CONFORMANCE_" + name.removeprefix("api-").upper().replace("-", "_") + "_URL"
        assert environment[key] == f"https://localhost:{port}"
    assert services["oidc"]["environment"] == {"JSON_CONFIG_PATH": "/config/config.json"}


@pytest.mark.req("BKO-R1")
def test_the_backoffice_is_a_production_process_with_an_address_of_its_own(
    override: dict[str, Any], repository_root: Path
) -> None:
    services = override["services"]
    caddyfile = (repository_root / "infra/e2e/Caddyfile.conformance").read_text(encoding="utf-8")
    environment = services["api-operator"]["environment"]

    assert "localhost:8451 {\n\ttls internal\n\treverse_proxy api-operator:8000" in caddyfile
    assert environment["APP_BACKOFFICE_URL"] == "https://localhost:8451"
    assert (
        services["conformance"]["environment"]["CONFORMANCE_OPERATOR_URL"]
        == (environment["APP_BACKOFFICE_URL"])
    )
    # As it is deployed: no environment named means production, with the public API's settings file.
    assert "APP_ENVIRONMENT" not in environment
    assert services["api-operator"]["env_file"] == services["api"]["env_file"]


@pytest.mark.req("CASE-OPS-006")
def test_only_a_process_that_is_not_production_holds_the_fixed_authenticator_secret(
    override: dict[str, Any], repository_root: Path
) -> None:
    holders = {
        name: service["environment"]
        for name, service in override["services"].items()
        if PUBLISHED_KEY_SETTING in service.get("environment", {})
    }

    assert "operations" in holders
    for name, environment in holders.items():
        assert environment[PUBLISHED_KEY_SETTING] == PUBLISHED_KEY, name
        assert environment["APP_ENVIRONMENT"] == "development", name
    operations = override["services"]["operations"]
    # Never started with the stack: a command is run in it and it ends.
    assert operations["profiles"] == ["operations"]
    # Every production process of the stack reads this file, and would refuse to start.
    assert PUBLISHED_KEY_SETTING not in read_environment_file(repository_root)
    for base_file in (COMPOSE_FILE, MAIL_FILE):
        assert PUBLISHED_KEY_SETTING not in (repository_root / base_file).read_text("utf-8")


def test_the_code_the_image_is_checked_against_is_the_one_of_rfc_6238() -> None:
    assert authenticator_code(b"12345678901234567890", 59 // 30) == "287082"


@pytest.mark.req("CTR-R30")
def test_the_stack_has_a_process_to_stop_and_a_process_for_each_refused_start(
    override: dict[str, Any],
) -> None:
    services = override["services"]
    suite = services["conformance"]

    # The process the shutdown cases stop: a drain the suite is told, and no proxy in front.
    drain = services["api-stop"]["environment"]["APP_SHUTDOWN_DRAIN_SECONDS"]
    assert suite["environment"]["CONFORMANCE_STOP_DRAIN_SECONDS"] == drain
    assert suite["environment"]["CONFORMANCE_STOP_URL"] == "http://api-stop:8000"
    assert suite["depends_on"]["api-stop"] == {"condition": "service_healthy"}
    # The suite signals and reads containers through the engine's socket, by the stack's name.
    assert any(volume.endswith(":/var/run/docker.sock") for volume in suite["volumes"])
    assert suite["environment"]["CONFORMANCE_STACK_NAME"].startswith("${E2E_PROJECT_NAME")
    # One process for each refused start, each on a database of its own, in the profile that
    # keeps the stack's wait from seeing a process that ends on purpose.
    for name in REFUSED_PROCESSES:
        assert services[name]["profiles"] == ["process"], name
        assert services[name]["restart"] == "no", name
    urls = {
        services[name]["environment"]["APP_DATABASE_URL"].rsplit("/", 1)[1]
        for name in REFUSED_PROCESSES
    }
    assert urls == {"unmigrated", "behind", "other_project"}
    # The control: in the same profile, on a fourth database of the same server, with the same
    # role, and with the image's health check, which its case waits for.
    control = services[CONTROL_PROCESS]
    assert control["profiles"] == ["process"]
    assert control["restart"] == "no"
    assert "healthcheck" not in control
    control_url = control["environment"]["APP_DATABASE_URL"]
    refused_url = services[REFUSED_PROCESSES[0]]["environment"]["APP_DATABASE_URL"]
    assert control_url.rsplit("/", 1) == [refused_url.rsplit("/", 1)[0], "control"]


@pytest.mark.req("CTR-R24")
def test_the_suite_is_a_member_of_the_workspace_and_a_task_runs_it(repository_root: Path) -> None:
    workspace = yaml.safe_load((repository_root / "pnpm-workspace.yaml").read_text("utf-8"))
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]

    assert "conformance" in workspace["packages"]
    assert tasks["conformance"]["depends"] == ["build:image", "web:install"]
    assert "pytest -m conformance" in tasks["conformance"]["run"]
    assert "pnpm --filter conformance run lint" in tasks["lint"]["run"]
    assert "pnpm --filter conformance run typecheck" in tasks["typecheck"]["run"]


@pytest.mark.req("CTR-R24")
def test_the_suite_imports_no_backend_code_and_opens_no_database(repository_root: Path) -> None:
    # CTR-R24: it imports only itself, the generated client and its own tools, and node's own.
    sources = [
        path
        for path in (repository_root / "conformance").rglob("*.ts")
        if "node_modules" not in path.parts
    ]
    assert sources
    for source in sources:
        text = source.read_text(encoding="utf-8")
        for match in IMPORT.finditer(text):
            target = match.group(1)
            assert target.startswith(("./", "../", "node:")) or target in ALLOWED_PACKAGES, (
                f"{source.name} imports {target}"
            )
            assert not re.search(r"\.\./\.\./(backend|frontend)", target), source.name
        assert not re.search(r"postgres|psycopg|DATABASE_URL", text, flags=re.IGNORECASE), (
            f"{source.name} names a database"
        )


def test_every_test_title_of_the_suite_starts_with_its_identifier(repository_root: Path) -> None:
    cases = (repository_root / "contract/behavior-cases.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"^- `(CONF-[A-Z]+-\d{3})`", cases, flags=re.MULTILINE))
    rows = (repository_root / "conformance/errors/invalid-inputs.ts").read_text("utf-8")
    titled: set[str] = set()
    for path in (repository_root / "conformance").rglob("*.test.ts"):
        if "node_modules" in path.parts or path.name == "wrapper.test.ts":
            continue
        for title in re.findall(r'\bit\(\s*`([^`]*)`|\bit\(\s*"([^"]*)"', path.read_text("utf-8")):
            text = title[0] or title[1]
            if text.startswith("${row.rule}: "):
                # The table of invalid inputs: each row names its own identifier.
                titled.update(re.findall(r'rule: "(CONF-[A-Z]+-\d{3})"', rows))
                continue
            match = re.match(r"(CONF-[A-Z]+-\d{3}): ", text)
            assert match, f"{path.name}: {text!r}"
            titled.add(match.group(1))
    assert titled <= listed, sorted(titled - listed)
    # A listed case with no test is a gap: it is named here, with what it waits for.
    assert listed - titled == PENDING_CASES, sorted(listed - titled)


@pytest.mark.req("CTR-R25")
def test_the_conformance_job_runs_the_task_and_is_planned_with_the_contract(
    repository_root: Path,
) -> None:
    workflow = read_workflow(repository_root / ".github/workflows/ci.yml")
    steps = workflow["jobs"]["conformance"]["steps"]

    assert [step["run"] for step in steps if "run" in step] == ["mise run conformance"]
    assert "conformance" in workflow["jobs"]["checks"]["needs"]


@pytest.mark.req("CTR-R36")
def test_the_suite_is_run_whole_unless_the_backend_declares_cases() -> None:
    assert suite_command(frozenset()) == []
    assert suite_command(frozenset({"CONF-ITEMS-001"})) == [
        "node_modules/.bin/vitest",
        "run",
        "--testNamePattern",
        skipping_pattern(frozenset({"CONF-ITEMS-001"})),
    ]


@pytest.mark.req("CTR-R36")
def test_the_command_of_a_backend_with_gaps_is_the_command_of_the_stack(
    override: dict[str, Any],
) -> None:
    # `docker compose run` replaces the whole command: only the filter may be added to it.
    command = override["services"]["conformance"]["command"]

    assert suite_command(frozenset({"CONF-ITEMS-001"}))[: len(command)] == command


@pytest.mark.req("CTR-R36")
def test_a_gap_past_its_end_date_stops_the_run_before_the_stack_starts(
    tmp_path: Path,
) -> None:
    (tmp_path / "backend-nest").mkdir()
    (tmp_path / "backend-nest/conformance-gaps.toml").write_text(
        '[[gaps]]\ncase = "CONF-ITEMS-001"\nreason = "Not built yet."\nexpires = 2027-03-02\n',
        encoding="utf-8",
    )
    nest = {"BACKEND": "nest"}

    assert cases_left_out(tmp_path, nest, date(2027, 3, 1)) == {"CONF-ITEMS-001"}
    assert cases_left_out(tmp_path, {}, date(2027, 3, 2)) == frozenset()
    with pytest.raises(RefusedGapsError, match="expired on 2027-03-02"):
        cases_left_out(tmp_path, nest, date(2027, 3, 2))


# --- The real stack ------------------------------------------------------------------


@pytest.mark.req("CTR-R25")
# First of the real-stack tests, before the module's stack exists: both take the same subnet.
@pytest.mark.conformance
def test_a_wrong_image_parameter_fails_clearly_before_any_case_runs(
    repository_root: Path,
) -> None:
    wrong = ConformanceStack(repository_root)
    wrong.environment["IMAGE"] = "dancing-no-such-image:none"
    # A stack a killed run left behind holds the subnet this one needs.
    ConformanceStack(repository_root).compose("down", "--volumes", "--remove-orphans", check=False)
    try:
        # Only the application's container: the other images need not be on the machine.
        result = wrong.compose("up", "--detach", "--no-deps", "--pull", "never", "api", check=False)
    finally:
        wrong.compose("down", "--volumes", "--remove-orphans", check=False)

    assert result.returncode != 0
    assert "dancing-no-such-image:none" in result.stderr


@pytest.fixture(scope="module")
def declared_cases(repository_root: Path) -> frozenset[str]:
    return cases_left_out(repository_root, os.environ, datetime.now(UTC).date())


@pytest.fixture(scope="module")
def stack(
    repository_root: Path, request: pytest.FixtureRequest, declared_cases: frozenset[str]
) -> Iterator[ConformanceStack]:
    running = ConformanceStack(repository_root)
    running.compose("down", "--volumes", "--remove-orphans", check=False)
    try:
        running.compose("up", "--detach", "--wait", capture=False)
        running.prepare_refused_processes()
        yield running
    finally:
        if request.session.testsfailed:
            running.compose("logs", "--no-color", check=False, capture=False)
        running.compose("down", "--volumes", "--remove-orphans", check=False)


@pytest.mark.req("CTR-R25")
@pytest.mark.conformance
def test_the_suite_passes_against_the_production_image(
    stack: ConformanceStack, declared_cases: frozenset[str]
) -> None:
    # The output is Vitest's own, live: its report is what a failure is read from.
    result = stack.compose(
        "run", "--rm", "conformance", *suite_command(declared_cases), capture=False, check=False
    )

    assert result.returncode == 0


@pytest.mark.conformance
def test_the_backend_runs_with_the_conformance_settings_and_the_production_environment(
    stack: ConformanceStack,
) -> None:
    script = (
        "from app.core.config import load_settings;"
        "settings = load_settings();"
        "print(settings.environment.value, ','.join(settings.enabled_locales))"
    )
    output = stack.compose("exec", "-T", "api", "python", "-c", script).stdout.split()

    assert output == ["production", "en,fr"]


@pytest.mark.req("CASE-OPS-006")
@pytest.mark.conformance
def test_the_image_prints_the_code_of_the_fixed_secret_and_refuses_the_secret_in_production(
    stack: ConformanceStack,
) -> None:
    command = ("python", "-m", "app.operations", "--json", "operators", "totp-code")
    run = ("run", "--rm", "--no-deps", "-T")

    first_step = int(time.time()) // 30
    printed = stack.compose(*run, "operations", *command)
    last_step = int(time.time()) // 30
    # The same service and secret, as production; `serve` is what the image starts by itself.
    as_production = (*run, "--env", "APP_ENVIRONMENT=production", "operations")
    refused = stack.compose(*as_production, *command, check=False)
    not_started = stack.compose(
        *as_production, "python", "-m", "app.serve", check=False, timeout=60
    )

    # The container took its instant somewhere between the two.
    assert json.loads(printed.stdout)["code"] in {
        authenticator_code(base64.b32decode(PUBLISHED_KEY), step)
        for step in range(first_step, last_step + 1)
    }
    assert refused.returncode == 1
    assert json.loads(refused.stdout)["ok"] is False
    assert not_started.returncode != 0
    assert PUBLISHED_KEY_SETTING in not_started.stderr
    assert PUBLISHED_KEY not in not_started.stderr
