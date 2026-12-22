"""The connection budget document states the defaults of the code, and the application never migrates.

ADR-0010 asks for a documented budget; ADR-0075 (rule 8) and ADR-0040 ask for migrations as a
separate step. A figure that drifts from the settings, or a start-up that upgrades the schema,
is caught here.
"""

import re
from pathlib import Path

from app.core.config import Settings

ROOT = Path(__file__).parents[2]
BUDGET = ROOT / "docs" / "connection-budget.md"
SOURCES = ROOT / "backend" / "src" / "app"


def test_the_budget_states_the_default_application_pool() -> None:
    settings = Settings()
    text = BUDGET.read_text(encoding="utf-8")

    figures = f"{settings.database_pool_size} + {settings.database_max_overflow}"
    total = settings.database_pool_size + settings.database_max_overflow

    assert re.search(rf"\| {total} \| {re.escape(figures)} \|", text)


def test_the_application_never_runs_a_migration() -> None:
    offenders = [
        str(path.relative_to(SOURCES))
        for path in SOURCES.rglob("*.py")
        if re.search(r"alembic\.command|command\.upgrade|\bupgrade\(", path.read_text("utf-8"))
    ]

    assert offenders == []
