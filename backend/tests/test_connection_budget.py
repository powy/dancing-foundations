"""The connection budget document states the application pool's defaults, and the application never migrates.

ADR-0010 asks for a documented budget; ADR-0075 (rule 8) and ADR-0040 ask for migrations as a
separate step. The migration test is a heuristic: it catches the obvious ways the application would
upgrade the schema itself, not every conceivable one.
"""

import re
from pathlib import Path

import pytest

from app.core.config import Settings

# The worker's figure in the document: the queue pool (4), its listening connection (1) and the
# engine of the running job (1). It is read from the code, not from a setting.
WORKER_CONNECTIONS = 6
MIGRATION_PATTERN = re.compile(
    r"alembic\.command|command\.upgrade|\bupgrade\(|\"alembic\"|\bheads\b"
)


def budget_text(repository_root: Path) -> str:
    return (repository_root / "docs" / "connection-budget.md").read_text(encoding="utf-8")


def default_api_connections() -> tuple[int, int]:
    size = Settings.model_fields["database_pool_size"].default
    overflow = Settings.model_fields["database_max_overflow"].default
    return size, overflow


def test_the_budget_states_the_default_application_pool(repository_root: Path) -> None:
    text = budget_text(repository_root)
    size, overflow = default_api_connections()

    assert f"| {size + overflow} | {size} + {overflow} |" in text
    assert f"API processes × {size + overflow}" in text


def test_the_worked_example_adds_up(repository_root: Path) -> None:
    text = budget_text(repository_root)
    size, overflow = default_api_connections()
    api = size + overflow
    # 2 API containers and 1 worker, doubled during a deployment, the migration step and a reserve of 5.
    total = 2 * 2 * api + 2 * WORKER_CONNECTIONS + 1 + 5

    assert f"worker processes × {WORKER_CONNECTIONS}" in text
    assert f"2 × 2 × {api} + 2 × {WORKER_CONNECTIONS} + 1 + 5 = {total}" in text


@pytest.mark.parametrize(
    "source",
    [
        "from alembic import command\ncommand.upgrade(config, 'heads')",
        "alembic.command.upgrade(config, 'head')",
        'subprocess.run(["alembic", "upgrade", "heads"], check=True)',
    ],
)
def test_the_migration_pattern_catches_an_upgrade(source: str) -> None:
    assert MIGRATION_PATTERN.search(source)


def test_the_application_never_runs_a_migration(repository_root: Path) -> None:
    sources = repository_root / "backend" / "src" / "app"
    offenders = [
        str(path.relative_to(sources))
        for path in sources.rglob("*.py")
        if MIGRATION_PATTERN.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
