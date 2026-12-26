"""The production image: its contents, its process and its scan (ADR-0078, ADR-0080, ADR-0082).

The first group reads the files and needs nothing running. The second, marked `image`, uses
Docker on the image that `mise run build:image` built, and on a throwaway database server of its
own; it runs with `mise run test:image`, not with the unit tests. Its last tests need the
network: Trivy downloads its vulnerability database.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import time
import tomllib
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import pytest

DOCKER = shutil.which("docker") or "docker"
MISE = shutil.which("mise") or "mise"
DOCKERFILE = "infra/Dockerfile"
FIXTURE_FOLDER = "scripts/tests/fixtures/vulnerable-image"
DEFAULT_IMAGE = "dancing-app:local"
IMAGE_NAME = os.environ.get("IMAGE", DEFAULT_IMAGE)
# The throwaway server is created with these values, whatever a developer's `.env` holds; they
# are the defaults of `.env.example`.
OWNER = ("app_owner", "app-owner-password")
APPLICATION = ("app_user", "app-user-password")
DATABASE = "app"
DATABASE_ENVIRONMENT = {
    "POSTGRES_DB": DATABASE,
    "DB_OWNER_USER": OWNER[0],
    "DB_OWNER_PASSWORD": OWNER[1],
    "DB_APP_USER": APPLICATION[0],
    "DB_APP_PASSWORD": APPLICATION[1],
}
# What `docker stop` allows before it kills the process. The application's defaults (a draining
# delay and a shutdown timeout) need a longer grace period, which a deployment sets (ADR-0100):
# the tests below stop an idle container, which ends within it.
DOCKER_GRACE_SECONDS = 10
STOP_ENDS = (0, 143)


def dockerfile_text(repository_root: Path) -> str:
    return (repository_root / DOCKERFILE).read_text(encoding="utf-8")


def final_stage(repository_root: Path) -> str:
    """Return the text of the last stage of the Dockerfile, the one that is shipped."""
    stages = re.split(r"^\s*FROM\s", dockerfile_text(repository_root), flags=RE_FLAGS)
    return stages[-1]


# Dockerfile instructions are not case-sensitive.
RE_FLAGS = re.MULTILINE | re.IGNORECASE
STAGE_NAMES = {"frontend", "backend"}


# --- The files -----------------------------------------------------------------------


def test_every_base_of_the_dockerfile_is_pinned_by_version_and_digest(
    repository_root: Path,
) -> None:
    text = dockerfile_text(repository_root)
    bases = re.findall(r"^\s*FROM\s+(?:--\S+\s+)*(\S+)", text, flags=RE_FLAGS)
    copied_from = re.findall(r"--from=(\S+)", text, flags=RE_FLAGS)
    external = [reference for reference in (*bases, *copied_from) if reference not in STAGE_NAMES]
    assert len(external) >= 4, external
    for reference in external:
        assert re.fullmatch(r"[\w./-]+:\d+(\.\d+)*(-[a-z]+)?@sha256:[0-9a-f]{64}", reference), (
            reference
        )


@pytest.mark.usefixtures("fastapi_backend")
def test_the_dockerfile_bases_match_the_pinned_tool_versions(repository_root: Path) -> None:
    text = dockerfile_text(repository_root)
    tools = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tools"]
    python_version = (repository_root / "backend/.python-version").read_text().strip()
    assert f"python:{python_version}-alpine@" in text
    assert f"node:{tools['node']}-slim@" in text
    assert f"astral-sh/uv:{tools['uv']}@" in text
    assert f"pnpm@{tools['pnpm']}" in text


def test_the_final_stage_holds_no_build_tool_and_starts_the_application_in_exec_form(
    repository_root: Path,
) -> None:
    stage = final_stage(repository_root)
    assert stage.startswith("python:"), "the shipped stage must not start from the Node image"
    instructions = "\n".join(line for line in stage.splitlines() if not line.startswith("#"))
    assert not re.findall(r"\b(?:node|uv|pnpm|npm|npx|corepack)\b", instructions), (
        "the shipped stage must hold no build tool"
    )
    assert 'CMD ["python", "-m", "app.serve"]' in stage
    assert re.search(r"^USER 10001:10001$", stage, flags=re.MULTILINE)
    assert "ENTRYPOINT" not in stage, (
        "an entrypoint script would stand between the signal and the app"
    )


def kept_by(dockerignore_lines: list[str], path: str) -> bool:
    """Say whether the build context keeps `path`: the last rule that matches decides."""
    kept = False
    for line in dockerignore_lines:
        if not line.strip() or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = line.removeprefix("!")
        if PurePosixPath(path).full_match(pattern) or PurePosixPath(path).full_match(
            f"{pattern}/**"
        ):
            kept = negated
    return kept


def test_the_build_context_leaves_out_secrets_and_dependency_folders(
    repository_root: Path,
) -> None:
    lines = (repository_root / ".dockerignore").read_text(encoding="utf-8").splitlines()
    rules = [line for line in lines if line.strip() and not line.startswith("#")]
    assert rules[0] == "**", "everything is left out first"
    for left_out in (
        ".env",
        "backend/.env",
        ".git/HEAD",
        "frontend/node_modules/react/index.js",
        "frontend/dist/index.html",
        "packages/api-client/node_modules/zod/index.js",
        "packages/theme/node_modules/@biomejs/biome/package.json",
        "backend/.venv/bin/python",
        "docs/adr/README.md",
        "infra/docker-compose.yml",
    ):
        assert not kept_by(lines, left_out), left_out
    for kept in (
        "backend/pyproject.toml",
        "backend/src/app/main.py",
        "backend/migrations/env.py",
        "frontend/package.json",
        "frontend/src/main.tsx",
        "package.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "packages/api-client/package.json",
        "packages/api-client/src/generated/sdk.gen.ts",
        "packages/theme/package.json",
        "packages/theme/theme.css",
    ):
        assert kept_by(lines, kept), kept


def test_the_image_carries_the_label_the_cleanup_selects_on(repository_root: Path) -> None:
    assert 'LABEL dancing.build="true"' in dockerfile_text(repository_root)


def test_the_build_labels_the_image_then_removes_only_the_unnamed_ones_of_the_project(
    repository_root: Path,
) -> None:
    mise = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))
    commands = mise["tasks"]["build:image"]["run"]

    assert "--label dancing.build=true" in mise["tasks"]["build:image:fastapi"]["run"]
    # Then the removal, whichever backend's image was built (CTR-R34).
    assert commands[0] == 'mise run "build:image:$BACKEND"'
    assert commands[1] == "docker image prune --force --filter label=dancing.build=true"


def test_no_task_or_workflow_deletes_images_without_the_label_or_volumes(
    repository_root: Path,
) -> None:
    files = [repository_root / "mise.toml", *(repository_root / ".github/workflows").glob("*.yml")]
    for file in files:
        text = file.read_text(encoding="utf-8")
        assert "system prune" not in text, file
        assert "image prune -a" not in text and "image prune --all" not in text, file
        assert not re.search(r"prune[^\n]*--volumes", text), file


def test_the_image_name_comes_from_configuration(repository_root: Path) -> None:
    example = (repository_root / ".env.example").read_text(encoding="utf-8")
    assert f"IMAGE={DEFAULT_IMAGE}" in example.splitlines()
    mise = (repository_root / "mise.toml").read_text(encoding="utf-8")
    assert f'"${{IMAGE:-{DEFAULT_IMAGE}}}"' in mise
    # The frontend's enabled languages reach the build, as they reach `build:web` (ADR-0076).
    assert "--build-arg ENABLED_LOCALES" in mise
    assert "ARG ENABLED_LOCALES" in dockerfile_text(repository_root)


def test_trivy_is_pinned_and_the_scan_blocks_on_every_severity(repository_root: Path) -> None:
    mise = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))
    assert "aqua:aquasecurity/trivy" in mise["tools"]
    command = mise["tasks"]["scan:image"]["run"]
    assert "--exit-code 1" in command
    # Trivy reads a `trivy.yaml` of the current folder by itself: such a file could soften the scan.
    assert not (repository_root / "trivy.yaml").exists()
    assert not (repository_root / "trivy.yml").exists()
    # Only the image the build just made, never one found elsewhere or pulled.
    assert "--image-src docker" in command
    assert "--severity UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL" in command
    # ADR-0078: no fix available does not hide a vulnerability.
    assert "--ignore-unfixed" not in command


# --- The real image ------------------------------------------------------------------


def run(
    *arguments: str, timeout: int = 120, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the arguments are built in this file
        [DOCKER, *arguments], capture_output=True, text=True, timeout=timeout, check=check
    )


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def database_url(role: tuple[str, str], host: str) -> str:
    return f"postgresql+psycopg://{role[0]}:{role[1]}@{host}/{DATABASE}"


class Database:
    """A throwaway server of the Compose file's `postgres` service, and its network."""

    def __init__(self, repository_root: Path) -> None:
        self.root = repository_root
        self.project = f"image-test-{uuid.uuid4().hex[:8]}"
        self.network = f"{self.project}_default"

    def compose(self, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        environment = {
            **os.environ,
            "COMPOSE_PROJECT_NAME": self.project,
            **DATABASE_ENVIRONMENT,
            "POSTGRES_PORT": str(free_port()),
        }
        return subprocess.run(  # noqa: S603 - the arguments are built in this file
            [DOCKER, "compose", "-f", "infra/docker-compose.yml", *arguments],
            cwd=self.root, env=environment, capture_output=True, text=True, check=check, timeout=300,
        )  # fmt: skip


@pytest.fixture(scope="module")
def database(repository_root: Path) -> Iterator[Database]:
    server = Database(repository_root)
    try:
        server.compose("up", "-d", "--wait", "postgres")
        yield server
    finally:
        server.compose("down", "--volumes", check=False)


@pytest.fixture(scope="module")
def migrated(database: Database) -> Database:
    """Apply the image's own migrations as the owner role: the image carries them (ADR-0011)."""
    run(
        "run", "--rm", "--network", database.network,
        "--env", f"APP_MIGRATION_DATABASE_URL={database_url(OWNER, 'postgres')}",
        "--env", f"APP_DATABASE_APPLICATION_ROLE={APPLICATION[0]}",
        IMAGE_NAME, "alembic", "upgrade", "heads",
    )  # fmt: skip
    return database


class Container:
    def __init__(self, name: str, port: int) -> None:
        self.name = name
        self.port = port

    def get(self, path: str) -> tuple[int, dict[str, str], str]:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}")  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=2) as response:  # noqa: S310
                return response.status, dict(response.headers), response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read().decode()

    def wait_until_ready(self) -> None:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            try:
                if self.get("/readyz")[0] == 200:
                    return
            except urllib.error.URLError, ConnectionError, TimeoutError:
                time.sleep(0.2)
        pytest.fail(f"the container was not ready in time:\n{run('logs', self.name).stdout}")


@pytest.fixture
def container(migrated: Database) -> Iterator[Container]:
    name = f"{migrated.project}-api-{uuid.uuid4().hex[:6]}"
    port = free_port()
    try:
        run(
            "run", "--detach", "--name", name, "--network", migrated.network,
            "--publish", f"127.0.0.1:{port}:8000",
            "--env", f"APP_DATABASE_URL={database_url(APPLICATION, 'postgres')}",
            IMAGE_NAME,
        )  # fmt: skip
        running = Container(name, port)
        running.wait_until_ready()
        yield running
    finally:
        run("rm", "--force", name, check=False)


@pytest.mark.image
def test_the_image_holds_no_node_and_no_build_tool() -> None:
    script = (
        "import shutil, pathlib, importlib.util;"
        "print([n for n in ('node','npm','npx','pnpm','corepack','uv','pip') if shutil.which(n)], "
        "pathlib.Path('/app/frontend/node_modules').exists(), "
        "importlib.util.find_spec('pip') is not None)"
    )
    output = run("run", "--rm", "--entrypoint", "python", IMAGE_NAME, "-c", script).stdout
    assert output.strip() == "[] False False", output


@pytest.mark.image
def test_the_image_runs_as_an_account_with_no_rights_and_starts_in_exec_form() -> None:
    configuration = json.loads(run("image", "inspect", IMAGE_NAME).stdout)[0]["Config"]
    assert configuration["User"] == "10001:10001"
    assert configuration["Cmd"] == ["python", "-m", "app.serve"]
    assert not configuration.get("Entrypoint")


@pytest.mark.image
def test_the_application_is_process_1_and_serves_the_page_with_the_security_headers(
    container: Container,
) -> None:
    command = run("exec", container.name, "python", "-c", "print(open('/proc/1/cmdline').read())")
    assert command.stdout.replace("\x00", " ").split()[-2:] == ["-m", "app.serve"]

    status, headers, body = container.get("/")
    assert status == 200
    assert '<div id="root">' in body or "<html" in body
    assert "content-security-policy" in {name.lower() for name in headers}
    assert container.get("/api/nothing-here")[0] == 404
    assert container.get("/healthz")[0] == 200


@pytest.mark.image
def test_sigterm_reaches_the_application_which_fails_readiness_then_stops_cleanly(
    container: Container,
) -> None:
    started = time.monotonic()
    run("kill", "--signal", "SIGTERM", container.name)
    statuses: list[int] = []
    deadline = started + DOCKER_GRACE_SECONDS
    while time.monotonic() < deadline:
        try:
            statuses.append(container.get("/readyz")[0])
        except urllib.error.URLError, ConnectionError, TimeoutError:
            break
        time.sleep(0.1)
    exit_code = int(run("wait", container.name, timeout=DOCKER_GRACE_SECONDS + 5).stdout)

    assert 503 in statuses, "readiness never failed: the signal did not reach the application"
    assert exit_code in STOP_ENDS
    assert time.monotonic() - started < DOCKER_GRACE_SECONDS


@pytest.mark.image
def test_docker_stop_ends_the_container_within_its_grace_period_without_a_kill(
    container: Container,
) -> None:
    started = time.monotonic()
    run("stop", container.name, timeout=DOCKER_GRACE_SECONDS + 20)
    elapsed = time.monotonic() - started
    state = json.loads(run("inspect", container.name).stdout)[0]["State"]

    assert state["ExitCode"] in STOP_ENDS, "137 means Docker had to kill the process"
    assert elapsed < DOCKER_GRACE_SECONDS


@pytest.mark.image
def test_the_image_runs_the_worker_which_takes_the_stop_signal_as_process_1(
    migrated: Database,
) -> None:
    name = f"{migrated.project}-worker-{uuid.uuid4().hex[:6]}"
    try:
        run(
            "run", "--detach", "--name", name, "--network", migrated.network,
            "--env", f"APP_DATABASE_URL={database_url(APPLICATION, 'postgres')}",
            IMAGE_NAME, "python", "-m", "app.worker",
        )  # fmt: skip
        deadline = time.monotonic() + 40
        while "Starting worker" not in run("logs", name).stderr + run("logs", name).stdout:
            state = json.loads(run("inspect", name).stdout)[0]["State"]
            assert state["Running"], f"the worker stopped:\n{run('logs', name).stderr}"
            assert time.monotonic() < deadline, "the worker did not start in time"
            time.sleep(0.3)
        started = time.monotonic()
        run("stop", name, timeout=DOCKER_GRACE_SECONDS + 20)
        elapsed = time.monotonic() - started
        state = json.loads(run("inspect", name).stdout)[0]["State"]
    finally:
        run("rm", "--force", name, check=False)

    assert state["ExitCode"] in STOP_ENDS, "137 means Docker had to kill the process"
    assert elapsed < DOCKER_GRACE_SECONDS


# --- Trivy on the image ----------------------------------------------------------------


def scan(image: str, repository_root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the arguments are built in this file
        [MISE, "run", "scan:image"],
        cwd=repository_root,
        env={**os.environ, "IMAGE": image},
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


@pytest.mark.image
def test_trivy_blocks_an_image_with_a_known_vulnerability(repository_root: Path) -> None:
    tag = f"image-test-fixture:{uuid.uuid4().hex[:8]}"
    run("build", "--tag", tag, str(repository_root / FIXTURE_FOLDER), timeout=300)
    try:
        result = scan(tag, repository_root)
    finally:
        run("image", "rm", "--force", tag, check=False)

    assert result.returncode != 0, result.stdout + result.stderr
    assert "CVE-" in result.stdout + result.stderr


@pytest.mark.image
def test_trivy_passes_the_production_image(repository_root: Path) -> None:
    result = scan(IMAGE_NAME, repository_root)

    assert result.returncode == 0, result.stdout + result.stderr
