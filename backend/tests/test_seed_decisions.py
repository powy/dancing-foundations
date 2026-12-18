"""The seed command's decisions that need no database (C10, CTR-R21)."""

import datetime as dt
import os
import subprocess
import sys
import uuid

import pytest

from app.core.config import Environment, Settings
from app.seed import DEMO_ITEMS, demo_items, refusal

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.UTC)


@pytest.mark.req("CTR-R21")
def test_the_demo_items_are_distinct_and_the_first_one_is_the_oldest() -> None:
    organization, account = uuid.uuid4(), uuid.uuid4()  # noqa: TID251 - a test's own identifiers

    items = demo_items(organization, account, NOW)

    assert [item.title for item in items] == [title for title, _ in DEMO_ITEMS]
    assert all(
        item.organization_id == organization and item.created_by == account for item in items
    )
    stamps = [item.created_at for item in items]
    assert stamps == sorted(set(stamps))
    assert max(stamps) < NOW


@pytest.mark.req("CTR-R21")
def test_production_is_refused_unless_it_is_allowed() -> None:
    production = Settings(environment=Environment.PRODUCTION)
    development = Settings(environment=Environment.DEVELOPMENT)

    assert refusal(production, allow_production=False) is not None
    assert refusal(production, allow_production=True) is None
    assert refusal(development, allow_production=False) is None


@pytest.mark.req("CTR-R21")
def test_the_command_refuses_production_with_exit_code_1() -> None:
    env = {**os.environ, "APP_ENVIRONMENT": "production"}  # noqa: TID251 - the child's environment
    completed = subprocess.run(  # noqa: S603 - this interpreter and a fixed module
        [sys.executable, "-m", "app.seed"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
    )

    assert completed.returncode == 1
    assert "refuses" in completed.stderr + completed.stdout
