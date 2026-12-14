from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Environment, Settings
from app.main import create_app


@pytest.fixture
def backend_root() -> Path:
    return Path(__file__).resolve().parent.parent


@pytest.fixture
def test_settings() -> Settings:
    return Settings(environment=Environment.TEST)


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as test_client:
        yield test_client
