"""The code of `main` runs on the revisions of a pull request, and on nothing else of it (ADR-0075)."""

from pathlib import Path

import pytest

from repo_checks.schema_overlay import overlay, versions_folders


def write(root: Path, name: str, content: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_the_revisions_of_the_pull_request_replace_those_of_main(tmp_path: Path) -> None:
    pull_request, main = tmp_path / "pull-request", tmp_path / "main"
    write(main, "backend/alembic.ini", "main ini")
    write(main, "backend/migrations/env.py", "main environment")
    write(main, "backend/migrations/app/versions/first.py", "first")
    write(main, "backend/migrations/app/versions/removed_by_the_pull_request.py", "removed")
    write(pull_request, "backend/alembic.ini", "pull request ini")
    write(pull_request, "backend/migrations/env.py", "pull request environment")
    write(pull_request, "backend/migrations/app/versions/first.py", "first")
    write(pull_request, "backend/migrations/app/versions/added.py", "added")
    write(pull_request, "backend/migrations/app/frozen_sql/schema.sql", "read by a revision")
    write(pull_request, "backend/migrations/auth/versions/second_series.py", "second series")
    write(pull_request, "backend/src/app/new_model.py", "code of the pull request")

    copied = overlay(pull_request, main)

    assert copied == [Path("backend/migrations/app"), Path("backend/migrations/auth")]
    assert sorted(path.name for path in (main / "backend/migrations/app/versions").iterdir()) == [
        "added.py",
        "first.py",
    ]
    assert (main / "backend/migrations/auth/versions/second_series.py").is_file()
    # A file a revision reads beside its `versions/` comes with it.
    assert (main / "backend/migrations/app/frozen_sql/schema.sql").is_file()
    assert (main / "backend/alembic.ini").read_text(encoding="utf-8") == "pull request ini"
    # What is not a revision stays the code of `main`.
    assert (main / "backend/migrations/env.py").read_text(encoding="utf-8") == "main environment"
    assert not (main / "backend/src").exists()


def test_a_package_that_holds_a_series_is_copied_whole(tmp_path: Path) -> None:
    pull_request, main = tmp_path / "pull-request", tmp_path / "main"
    write(main, "backend/alembic.ini", "main ini")
    write(main, "packages/auth/pyproject.toml", "old package")
    write(main, "packages/auth/src/auth/migrations/versions/removed.py", "removed")
    write(pull_request, "backend/alembic.ini", "pull request ini")
    write(pull_request, "packages/auth/pyproject.toml", "new package")
    write(pull_request, "packages/auth/src/auth/migrations/versions/first.py", "first")
    write(pull_request, "packages/auth/.venv/lib/leftover.py", "an environment")
    # A package that is not Python's has no `pyproject.toml`: it is not a series' package.
    write(pull_request, "packages/api-client/package.json", "{}")

    copied = overlay(pull_request, main)

    assert copied == [Path("packages/auth")]
    assert (main / "packages/auth/pyproject.toml").read_text(encoding="utf-8") == "new package"
    assert (main / "packages/auth/src/auth/migrations/versions/first.py").is_file()
    assert not (main / "packages/auth/src/auth/migrations/versions/removed.py").exists()
    assert not (main / "packages/auth/.venv").exists()
    assert not (main / "packages/api-client").exists()


def test_a_checkout_without_migrations_has_no_folder_of_revisions(tmp_path: Path) -> None:
    assert versions_folders(tmp_path) == []


def test_the_overlay_refuses_to_delete_the_revisions_of_the_pull_request_itself(
    tmp_path: Path,
) -> None:
    write(tmp_path, "backend/alembic.ini", "ini")
    write(tmp_path, "backend/migrations/app/versions/first.py", "first")

    for target in (tmp_path, tmp_path / "backend", tmp_path / "inside"):
        with pytest.raises(ValueError, match="refused"):
            overlay(tmp_path, target)

    assert (tmp_path / "backend/migrations/app/versions/first.py").is_file()


def test_the_overlay_refuses_a_folder_that_holds_no_backend(tmp_path: Path) -> None:
    pull_request = tmp_path / "pull-request"
    write(pull_request, "backend/alembic.ini", "ini")

    with pytest.raises(ValueError, match="no backend"):
        overlay(pull_request, tmp_path / "empty")
