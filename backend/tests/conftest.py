from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic.config import Config
from database_clones import WorkerTemplates, cloned_from
from database_server import ClonedDatabase, TestServer
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.config import Environment, Settings
from app.core.flags import FLAGS
from app.core.telemetry import start_telemetry
from app.main import create_app

CLONE_SECONDS = "clone_seconds"
# The property that carries a test's `req` identifiers into the JUnit report (CTR-R13).
REQUIREMENT_PROPERTY = "req"


@pytest.fixture(autouse=True)
def record_requirements(request: pytest.FixtureRequest) -> None:
    """Write each `req` marker of the test in the JUnit report, where the case check reads it.

    The report only lists passing and failing tests; `scripts/` reads these properties to say
    which `CASE-` of `contract/behavior-cases.md` has a passing test (CTR-R13).
    """
    for marker in request.node.iter_markers("req"):
        request.node.user_properties.append((REQUIREMENT_PROPERTY, marker.args[0]))


@pytest.fixture(scope="session")
def backend_root() -> Path:
    return Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def repository_root(backend_root: Path) -> Path:
    return backend_root.parent


@pytest.fixture
def test_settings() -> Settings:
    # Every declared flag is on (ADR-0089); a test of a flag's off path builds its own settings.
    return Settings(
        environment=Environment.TEST, enabled_flags=frozenset(flag.name for flag in FLAGS)
    )


@pytest.fixture
def client(test_settings: Settings) -> TestClient:
    """A client that does not run the lifespan, so it needs no database.

    The start-up checks need one: their tests (`tests/database/test_startup.py`) run it.
    """
    return TestClient(create_app(test_settings))


DATABASE_VARIABLES = (
    "APP_DATABASE_URL",
    "APP_MIGRATION_DATABASE_URL",
    "APP_DATABASE_APPLICATION_ROLE",
)


@pytest.fixture(autouse=True)
def no_development_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test never reaches the development database through the variables `mise` sets.

    A test that needs a database asks for `cloned_database` and sets these itself.
    """
    for name in DATABASE_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def test_server() -> TestServer:
    return TestServer()


@pytest.fixture(scope="session")
def worker_templates(
    test_server: TestServer, worker_id: str, backend_root: Path
) -> Iterator[WorkerTemplates]:
    """This worker's two templates, built when a test first needs one (ADR-0031).

    `worker_id` is pytest-xdist's: `gw0`, `gw1`, and `master` when the run is not parallel.
    """
    templates = WorkerTemplates(test_server, worker_id, Config(str(backend_root / "alembic.ini")))
    yield templates
    templates.close()


@contextmanager
def _clone_for_a_test(
    request: pytest.FixtureRequest, test_server: TestServer, source: str
) -> Iterator[ClonedDatabase]:
    with cloned_from(test_server, source) as (database, seconds):
        request.node.user_properties.append((CLONE_SECONDS, seconds))
        yield database


@pytest.fixture
def cloned_database(
    request: pytest.FixtureRequest, test_server: TestServer, worker_templates: WorkerTemplates
) -> Iterator[ClonedDatabase]:
    """The test's own database, migrated to every head, dropped afterwards.

    The test-only administrator creates it and the owner role owns it, so it behaves as
    production's. Never `autouse`: a test that needs one carries the `database` marker,
    which `mise run test` selects and `mise run test:unit` does not.
    """
    with _clone_for_a_test(request, test_server, worker_templates.migrated_template()) as database:
        yield database


@pytest.fixture
def empty_database(
    request: pytest.FixtureRequest, test_server: TestServer, worker_templates: WorkerTemplates
) -> Iterator[ClonedDatabase]:
    """The test's own database with the roles and nothing else, for a test that migrates it."""
    with _clone_for_a_test(request, test_server, worker_templates.empty_template()) as database:
        yield database


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Say how long the clones took: ADR-0031 switches strategy past a share of the run."""
    seconds = [
        float(value)
        for reports in terminalreporter.stats.values()
        for report in reports
        # Every phase of a test carries its properties: count the call once.
        if getattr(report, "when", None) == "call"
        for key, value in getattr(report, "user_properties", [])
        if key == CLONE_SECONDS
    ]
    if seconds:
        terminalreporter.write_sep(
            "-",
            f"database clones: {len(seconds)}, total {sum(seconds):.2f} s, "
            f"mean {1000 * sum(seconds) / len(seconds):.0f} ms, max {1000 * max(seconds):.0f} ms",
        )


@pytest.fixture(scope="session")
def span_exporter() -> InMemorySpanExporter:
    """The in-memory exporter of the process's one tracer provider (ADR-0050).

    The OpenTelemetry providers are set once per process (a lifespan may have set them), so the
    provider is shared, the exporter is added to it, and it is
    emptied before each test that asks for `spans`.
    """
    exporter = InMemorySpanExporter()
    telemetry = start_telemetry(Settings(environment=Environment.TEST))
    telemetry.tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
    return exporter


@pytest.fixture
def spans(span_exporter: InMemorySpanExporter) -> InMemorySpanExporter:
    span_exporter.clear()
    return span_exporter
