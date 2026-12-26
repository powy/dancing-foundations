"""Shared fixtures for the tests of the repository's checks and tool configuration."""

from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


@pytest.fixture
def fastapi_backend(repository_root: Path) -> None:
    """Skip a test that reads FastAPI's own files once a project has deleted that backend (CTR-R34)."""
    if not (repository_root / "backend/pyproject.toml").is_file():
        pytest.skip("this repository no longer holds the FastAPI backend")
