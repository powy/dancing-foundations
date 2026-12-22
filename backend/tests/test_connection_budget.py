"""The connection budget document states the application pool's defaults, and the application never migrates.

ADR-0010 asks for a documented budget; ADR-0075 (rule 8) and ADR-0040 ask for migrations as a
separate step. The second test is a heuristic: it catches the obvious ways the application would
upgrade the schema itself, not every conceivable one.
"""

import re
from pathlib import Path

from app.core.config import Settings


def test_the_budget_states_the_default_application_pool(repository_root: Path) -> None:
    text = (repository_root / "docs" / "connection-budget.md").read_text(encoding="utf-8")
    size = Settings.model_fields["database_pool_size"].default
    overflow = Settings.model_fields["database_max_overflow"].default

    assert f"| {size + overflow} | {size} + {overflow} |" in text
    assert f"API processes × {size + overflow}" in text


def test_the_application_never_runs_a_migration(repository_root: Path) -> None:
    sources = repository_root / "backend" / "src" / "app"
    pattern = re.compile(r"alembic\.command|command\.upgrade|\bupgrade\(|\"alembic\"|\bheads\b")
    offenders = [
        str(path.relative_to(sources))
        for path in sources.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
