"""The local services and their database roles (ADR-0032, ADR-0035, ADR-0081).

Two groups. The first reads the files and needs nothing running. The second, marked
`services`, starts the real services with Docker Compose and talks to them with the real
roles: it runs with `mise run test:services`, not with the unit tests.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import tomllib
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

COMPOSE_FILE = "infra/docker-compose.yml"
# Resolved once, so a command names its program by full path.
DOCKER = shutil.which("docker") or "docker"
VARIABLE = re.compile(r"\$\{(?P<name>[A-Z_]+)(?::-(?P<default>[^}]*))?\}")
PASSWORD_VARIABLES = {
    "POSTGRES_SUPERUSER_PASSWORD",
    "DB_OWNER_PASSWORD",
    "DB_APP_PASSWORD",
    "DB_TEST_ADMIN_PASSWORD",
}


@pytest.fixture
def compose(repository_root: Path) -> dict[str, Any]:
    document = yaml.safe_load((repository_root / COMPOSE_FILE).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def read_environment_example(repository_root: Path) -> dict[str, str]:
    lines = (repository_root / ".env.example").read_text(encoding="utf-8").splitlines()
    pairs = [line.split("=", 1) for line in lines if line.strip() and not line.startswith("#")]
    return {name: value for name, value in pairs}


def compose_defaults(compose_text: str) -> dict[str, set[str | None]]:
    """Every default each variable has in the file, since a variable may appear twice."""
    defaults: dict[str, set[str | None]] = {}
    for match in VARIABLE.finditer(compose_text):
        defaults.setdefault(match["name"], set()).add(match["default"])
    return defaults


def test_compose_provides_the_services(compose: dict[str, Any]) -> None:
    assert set(compose["services"]) == {
        "postgres",
        "postgres-test",
        "mailpit",
        "oidc",
        "observability",
        "storage",
    }


def test_the_observability_stack_is_a_profile_no_task_starts_by_default(
    compose: dict[str, Any], repository_root: Path
) -> None:
    # Never required to run, test or develop (ADR-0050): only its own task starts it, and
    # `docker compose up` without the profile skips it.
    assert compose["services"]["observability"]["profiles"] == ["observability"]
    for name in ("postgres", "postgres-test", "mailpit", "oidc"):
        assert "profiles" not in compose["services"][name]
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]
    assert tasks["services:observability"]["run"] == (
        "docker compose --profile observability up -d --wait observability"
    )
    for name, task in tasks.items():
        if name != "services:observability":
            assert "observability" not in json.dumps(task), name


def test_the_s3_emulator_is_a_profile_only_its_tasks_start(
    compose: dict[str, Any], repository_root: Path
) -> None:
    # The everyday run uses local disk (ADR-0057): the emulator starts with `services:storage`
    # alone, and only that task and the one that tests against it name it.
    emulator = compose["services"]["storage"]
    assert emulator["profiles"] == ["storage"]
    assert re.fullmatch(
        r"chrislusf/seaweedfs:\$\{STORAGE_EMULATOR_VERSION:-\d+\.\d+\}", emulator["image"]
    )
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]
    assert (
        tasks["services:storage"]["run"] == "docker compose --profile storage up -d --wait storage"
    )
    assert tasks["test:storage"]["depends"] == ["services:storage"]
    for name, task in tasks.items():
        if name not in ("services:storage", "test:storage"):
            assert "--profile storage" not in json.dumps(task), name
            assert "services:storage" not in task.get("depends", []), name


def test_the_project_name_ports_and_version_come_from_configuration(
    compose: dict[str, Any],
) -> None:
    # A literal port or name would stop two copies of the repository running side by side.
    assert VARIABLE.fullmatch(compose["name"])
    for service in compose["services"].values():
        for port in service["ports"]:
            assert re.fullmatch(r"127\.0\.0\.1:\$\{[A-Z_]+:-\d+\}:\d+", port), port
    assert VARIABLE.search(compose["services"]["postgres"]["image"])
    assert VARIABLE.search(compose["services"]["postgres-test"]["image"])


def test_every_port_is_open_on_the_loopback_only(compose: dict[str, Any]) -> None:
    for service in compose["services"].values():
        for port in service["ports"]:
            assert port.startswith("127.0.0.1:"), port


def test_the_images_name_a_version(compose: dict[str, Any]) -> None:
    mailpit = compose["services"]["mailpit"]["image"]
    assert re.fullmatch(r"axllent/mailpit:v\d+\.\d+\.\d+", mailpit)
    oidc = compose["services"]["oidc"]["image"]
    assert re.fullmatch(r"ghcr\.io/navikt/mock-oauth2-server:\d+\.\d+\.\d+", oidc)


def test_the_test_server_is_disposable_and_not_durable(compose: dict[str, Any]) -> None:
    test_server = compose["services"]["postgres-test"]
    assert "tmpfs" in test_server
    assert "volumes" not in test_server or all(
        not str(volume).startswith("postgres-data") for volume in test_server["volumes"]
    )
    command = " ".join(test_server["command"])
    for setting in ("fsync=off", "synchronous_commit=off", "full_page_writes=off"):
        assert setting in command


def test_the_development_server_keeps_its_data_and_its_durability(
    compose: dict[str, Any],
) -> None:
    development = compose["services"]["postgres"]
    assert "command" not in development
    assert "tmpfs" not in development
    assert "postgres-data" in compose["volumes"]


def test_only_the_test_server_receives_the_test_administrator(compose: dict[str, Any]) -> None:
    development = compose["services"]["postgres"]["environment"]
    test_server = compose["services"]["postgres-test"]["environment"]
    assert not any(name.startswith("DB_TEST_ADMIN") for name in development)
    assert {"DB_TEST_ADMIN_USER", "DB_TEST_ADMIN_PASSWORD"} <= set(test_server)


def test_the_defaults_of_the_compose_file_are_those_of_the_example_environment(
    repository_root: Path,
) -> None:
    # The Compose file must run without a `.env`; `.env.example` documents the same values.
    defaults = compose_defaults((repository_root / COMPOSE_FILE).read_text(encoding="utf-8"))
    example = read_environment_example(repository_root)
    # `.env.example` may later hold variables the Compose file does not read.
    assert defaults.keys() <= example.keys()
    assert {name: {example[name]} for name in defaults} == defaults


def test_the_passwords_of_the_example_environment_are_not_secrets(
    repository_root: Path,
) -> None:
    # Each is the password of a disposable local service, and says so by its value.
    example = read_environment_example(repository_root)
    assert PASSWORD_VARIABLES <= example.keys()
    for name in PASSWORD_VARIABLES:
        assert re.fullmatch(r"[a-z-]+-password", example[name]), name


def test_the_mise_tasks_start_the_services_and_wait_for_them(repository_root: Path) -> None:
    mise = (repository_root / "mise.toml").read_text(encoding="utf-8")
    assert 'run = "docker compose up -d --wait postgres mailpit"' in mise
    assert 'run = "docker compose up -d --wait postgres-test mailpit oidc"' in mise
    assert 'COMPOSE_FILE = "infra/docker-compose.yml"' in mise


# --- Against the real services -------------------------------------------------------


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class Stack:
    """One copy of the services, under its own project name and ports."""

    def __init__(self, repository_root: Path) -> None:
        self.root = repository_root
        self.environment = {
            "COMPOSE_PROJECT_NAME": f"services-test-{uuid.uuid4().hex[:8]}",
            "POSTGRES_PORT": str(free_port()),
            "POSTGRES_TEST_PORT": str(free_port()),
            "MAILPIT_SMTP_PORT": str(free_port()),
            "MAILPIT_HTTP_PORT": str(free_port()),
            "OIDC_PORT": str(free_port()),
        }

    def compose(self, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [DOCKER, "compose", "-f", COMPOSE_FILE, *arguments],
            cwd=self.root,
            env={**os.environ, **self.environment},
            capture_output=True,
            text=True,
            check=check,
            timeout=300,
        )

    def psql(
        self, service: str, role: str, password: str, database: str, sql: str
    ) -> subprocess.CompletedProcess[str]:
        """Run one statement as `role`, through the network so the password is checked.

        The server trusts its own loopback address, so `127.0.0.1` would skip the password.
        """
        return self.compose(
            "exec", "-T", "-e", f"PGPASSWORD={password}", service,
            "psql", "-h", service, "-U", role, "-d", database, "-At", "-c", sql,
            check=False,
        )  # fmt: skip


@pytest.fixture(scope="module")
def stack(repository_root: Path) -> Iterator[Stack]:
    running = Stack(repository_root)
    try:
        running.compose("up", "-d", "--wait")
        yield running
    finally:
        running.compose("down", "--volumes", check=False)


OWNER = ("app_owner", "app-owner-password")
APPLICATION = ("app_user", "app-user-password")
TEST_ADMIN = ("app_test_admin", "app-test-admin-password")


@pytest.mark.services
def test_every_service_is_healthy(stack: Stack) -> None:
    listing = stack.compose("ps", "--format", "json").stdout.strip().splitlines()
    states = {json.loads(line)["Service"]: json.loads(line)["Health"] for line in listing}
    # The mock identity provider's image has no shell, so no health check: it only runs.
    assert states == {
        "postgres": "healthy",
        "postgres-test": "healthy",
        "mailpit": "healthy",
        "oidc": "",
    }


@pytest.mark.services
@pytest.mark.parametrize(("service", "expected"), [("postgres", "on"), ("postgres-test", "off")])
def test_durability_is_off_on_the_test_server_only(
    stack: Stack, service: str, expected: str
) -> None:
    for setting in ("fsync", "synchronous_commit", "full_page_writes"):
        shown = stack.compose(
            "exec", "-T", service, "sh", "-c",
            f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -c "show {setting}"',
        ).stdout.strip()  # fmt: skip
        assert shown == expected, f"{service} {setting}"


@pytest.mark.services
def test_the_owner_creates_a_table_and_the_application_role_uses_it(stack: Stack) -> None:
    created = stack.psql("postgres", *OWNER, "app", "CREATE TABLE proof (id integer)")
    assert created.returncode == 0, created.stderr
    # No right comes with the table: the migration that creates it grants what it needs.
    refused = stack.psql("postgres", *APPLICATION, "app", "SELECT * FROM proof")
    assert "permission denied for table proof" in refused.stderr
    stack.psql("postgres", *OWNER, "app", "GRANT SELECT ON proof TO app_user")
    allowed = stack.psql("postgres", *APPLICATION, "app", "SELECT * FROM proof")
    assert allowed.returncode == 0, allowed.stderr


@pytest.mark.services
def test_the_application_role_cannot_create_a_table(stack: Stack) -> None:
    refused = stack.psql("postgres", *APPLICATION, "app", "CREATE TABLE intruder (id integer)")
    assert refused.returncode != 0
    assert "permission denied for schema public" in refused.stderr


@pytest.mark.services
def test_the_application_role_cannot_switch_to_the_owner_role(stack: Stack) -> None:
    refused = stack.psql("postgres", *APPLICATION, "app", "SET ROLE app_owner")
    assert 'permission denied to set role "app_owner"' in refused.stderr


@pytest.mark.services
@pytest.mark.parametrize(
    "statement",
    ["SET ROLE postgres", "CREATE ROLE intruder", "CREATE DATABASE intruder"],
)
def test_the_owner_role_is_not_a_superuser(stack: Stack, statement: str) -> None:
    refused = stack.psql("postgres", *OWNER, "app", statement)
    assert refused.returncode != 0
    assert "permission denied" in refused.stderr


@pytest.mark.services
def test_a_wrong_password_is_refused(stack: Stack) -> None:
    # The roles have the passwords of the configuration, and no other.
    refused = stack.psql("postgres", "app_user", "wrong", "app", "SELECT 1")
    assert refused.returncode != 0
    assert "password authentication failed" in refused.stderr


@pytest.mark.services
def test_nobody_else_connects_to_the_database(stack: Stack) -> None:
    # `PUBLIC` holds no right on the database: a role the script did not name is refused.
    stack.compose(
        "exec", "-T", "postgres", "sh", "-c",
        "psql -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\" "
        "-c \"CREATE ROLE stranger LOGIN PASSWORD 'x'\"",
    )  # fmt: skip
    refused = stack.psql("postgres", "stranger", "x", "app", "SELECT 1")
    assert refused.returncode != 0
    assert "permission denied for database" in refused.stderr


@pytest.mark.services
def test_the_test_administrator_exists_on_the_test_server_only(stack: Stack) -> None:
    for service, expected in (("postgres", "0"), ("postgres-test", "1")):
        count = stack.compose(
            "exec", "-T", service, "sh", "-c",
            "psql -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\" -At "
            "-c \"SELECT count(*) FROM pg_roles WHERE rolname = 'app_test_admin'\"",
        ).stdout.strip()  # fmt: skip
        assert count == expected, service


@pytest.mark.services
def test_the_test_administrator_clones_and_drops_a_database_without_superuser_rights(
    stack: Stack,
) -> None:
    clone = stack.psql(
        "postgres-test", *TEST_ADMIN, "postgres",
        "CREATE DATABASE clone TEMPLATE app_test OWNER app_owner",
    )  # fmt: skip
    assert clone.returncode == 0, clone.stderr
    dropped = stack.psql("postgres-test", *TEST_ADMIN, "postgres", "DROP DATABASE clone")
    assert dropped.returncode == 0, dropped.stderr
    refused = stack.psql("postgres-test", *TEST_ADMIN, "postgres", "CREATE ROLE intruder")
    assert "permission denied" in refused.stderr


@pytest.mark.services
def test_a_second_copy_runs_beside_the_first(stack: Stack, repository_root: Path) -> None:
    # Another name and other ports, as a second `.env` would give.
    second = Stack(repository_root)
    try:
        second.compose("up", "-d", "--wait", "postgres", "mailpit")
        assert second.psql("postgres", *OWNER, "app", "SELECT 1").returncode == 0
        assert stack.psql("postgres", *OWNER, "app", "SELECT 1").returncode == 0
    finally:
        second.compose("down", "--volumes", check=False)


@pytest.mark.services
@pytest.mark.parametrize("service", ["postgres", "mailpit"])
def test_each_image_exists_for_amd64_and_arm64(stack: Stack, service: str) -> None:
    image = stack.compose("config", "--format", "json").stdout
    reference = json.loads(image)["services"][service]["image"]
    manifest = subprocess.run(
        [DOCKER, "manifest", "inspect", reference],
        capture_output=True, text=True, check=True, timeout=120,
    )  # fmt: skip
    platforms = {
        (entry["platform"]["os"], entry["platform"]["architecture"])
        for entry in json.loads(manifest.stdout)["manifests"]
    }
    assert {("linux", "amd64"), ("linux", "arm64")} <= platforms
