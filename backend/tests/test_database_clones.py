"""The rules of the clone helper that need no server (ADR-0031).

The helper creates and drops databases with an administrator role, so it refuses what is
not its own before it connects: another server, another name.
"""

import shutil
from pathlib import Path

import pytest
from alembic.config import Config
from database_clones import (
    DatabaseRefusedError,
    administrator,
    migrations_hash,
    refusal_for_live_server,
    refusal_for_name,
    refusal_for_server,
)
from database_server import TestServer


@pytest.fixture
def server(test_server: TestServer) -> TestServer:
    return test_server


def test_the_helper_refuses_the_development_server(server: TestServer) -> None:
    development = server.model_copy(update={"postgres_test_port": server.postgres_port})

    assert refusal_for_server(development) is not None
    with pytest.raises(DatabaseRefusedError, match="development"), administrator(development):
        pytest.fail("the helper connected to the development server")


def test_the_helper_refuses_the_development_database(server: TestServer) -> None:
    same_name = server.model_copy(update={"postgres_test_db": server.postgres_db})

    assert refusal_for_server(same_name) is not None


def test_the_helper_accepts_the_test_server_as_configured(server: TestServer) -> None:
    assert refusal_for_server(server) is None


def test_a_server_that_keeps_its_data_safe_is_not_the_test_server() -> None:
    assert refusal_for_live_server(fsync="on", is_superuser="off") is not None
    assert refusal_for_live_server(fsync="off", is_superuser="on") is not None
    assert refusal_for_live_server(fsync="off", is_superuser="off") is None


@pytest.mark.parametrize("name", ["app", "app_test", "postgres", "template1", "test", "test_"])
def test_the_helper_refuses_a_name_that_is_not_one_of_its_own(name: str) -> None:
    assert refusal_for_name(name) is not None


@pytest.mark.parametrize(
    "name",
    ["test_clone_0123abcd", "test_worker_gw0_deadbeef", "test_template_deadbeef"],
)
def test_the_helper_accepts_the_names_it_gives(name: str) -> None:
    assert refusal_for_name(name) is None


def test_a_name_cannot_carry_more_than_a_name() -> None:
    assert refusal_for_name('test_clone_x"; DROP DATABASE app; --') is not None
    assert refusal_for_name("test_clone_" + "a" * 80) is not None


@pytest.fixture
def copied_configuration(backend_root: Path, tmp_path: Path) -> Config:
    copy = tmp_path / "backend"
    copy.mkdir()
    shutil.copy(backend_root / "alembic.ini", copy)
    shutil.copytree(
        backend_root / "migrations",
        copy / "migrations",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    return Config(str(copy / "alembic.ini"))


def test_the_hash_is_the_same_for_the_same_migrations(copied_configuration: Config) -> None:
    assert migrations_hash(copied_configuration) == migrations_hash(copied_configuration)


def test_a_new_revision_changes_the_hash(copied_configuration: Config) -> None:
    before = migrations_hash(copied_configuration)
    versions = Path(copied_configuration.config_file_name or "").parent / "migrations/app/versions"

    (versions / "20261213_added.py").write_text("revision = 'x'\n", encoding="utf-8")

    assert migrations_hash(copied_configuration) != before


def test_an_edited_revision_changes_the_hash(copied_configuration: Config) -> None:
    before = migrations_hash(copied_configuration)
    versions = Path(copied_configuration.config_file_name or "").parent / "migrations/app/versions"
    revision = sorted(versions.glob("*.py"))[0]

    revision.write_text(revision.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")

    assert migrations_hash(copied_configuration) != before


def test_the_environment_of_the_migrations_changes_the_hash(copied_configuration: Config) -> None:
    before = migrations_hash(copied_configuration)
    environment = Path(copied_configuration.config_file_name or "").parent / "migrations/env.py"

    environment.write_text(environment.read_text(encoding="utf-8") + "\n# edited\n")

    assert migrations_hash(copied_configuration) != before


def test_every_series_is_part_of_the_hash(copied_configuration: Config, tmp_path: Path) -> None:
    other_series = tmp_path / "other" / "versions"
    other_series.mkdir(parents=True)
    configuration_file = Path(copied_configuration.config_file_name or "")

    text = configuration_file.read_text(encoding="utf-8")
    configuration_file.write_text(
        text.replace(
            "version_locations = %(here)s/migrations/app/versions",
            f"version_locations = %(here)s/migrations/app/versions;{other_series}",
        ),
        encoding="utf-8",
    )
    configured = Config(str(configuration_file))
    with_empty_series = migrations_hash(configured)
    (other_series / "20261214_second_series.py").write_text("revision = 'y'\n", encoding="utf-8")

    assert migrations_hash(configured) != with_empty_series


def test_the_authentication_package_series_is_part_of_the_hash(
    copied_configuration: Config,
) -> None:
    configuration_file = Path(copied_configuration.config_file_name or "")
    text = configuration_file.read_text(encoding="utf-8")
    assert "foundation_auth:migrations/versions" in text
    with_package = migrations_hash(copied_configuration)

    configuration_file.write_text(
        text.replace(";foundation_auth:migrations/versions", ""), encoding="utf-8"
    )

    assert migrations_hash(Config(str(configuration_file))) != with_package
