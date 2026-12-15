"""Give the code of `main` the schema of a pull request, to run its tests against it (ADR-0075).

The deployed code runs against the new schema during a deployment, before it is replaced:
the tests of `main` must still pass on that schema. The schema is what the revisions build,
so the revisions of the pull request (`alembic.ini`, which names the series' folders, and every
series folder whole: its `versions/` and the files its revisions read, such as a frozen SQL script)
replace those of the `main` checkout; its `env.py`, its models and its tests stay: a change to `env.py` is checked by the pull request's own database tests, and a pull
request that needs a new `env.py` for its revisions fails here, which is the safe direction.
A Python package under `packages/` holds its series inside it (the authentication package's,
ADR-0011, found from the installed package): the package is copied whole, so the revisions that
`alembic.ini` names are there. The caller installs it into `main`'s environment.
The tests of the migrations themselves belong to the pull request's code and are not run.
"""

import shutil
import sys
from pathlib import Path

BACKEND = Path("backend")
MIGRATIONS = BACKEND / "migrations"
PACKAGES = Path("packages")
NEVER_COPIED = shutil.ignore_patterns("__pycache__", ".venv", ".mypy_cache", ".pytest_cache")


def versions_folders(root: Path) -> list[Path]:
    """List the folders of revisions under a checkout, relative to it."""
    return sorted(
        folder.relative_to(root)
        for folder in (root / MIGRATIONS).glob("*/versions")
        if folder.is_dir()
    )


def series_folders(root: Path) -> list[Path]:
    """List the folders of the migration series under a checkout (each holds a `versions/`)."""
    return [folder.parent for folder in versions_folders(root)]


def python_packages(root: Path) -> list[Path]:
    """List the Python packages under a checkout's `packages/`, relative to it."""
    return sorted(
        file.parent.relative_to(root) for file in (root / PACKAGES).glob("*/pyproject.toml")
    )


def is_same_or_nested(first: Path, second: Path) -> bool:
    first, second = first.resolve(), second.resolve()
    return first == second or first in second.parents or second in first.parents


def overlay(pull_request: Path, main_root: Path) -> list[Path]:
    """Replace the series of `main_root` by those of `pull_request`; return the folders copied.

    It deletes revisions, so it refuses a target that is, contains or lies inside the pull
    request's own checkout, and a folder that is not a backend.
    """
    if is_same_or_nested(pull_request, main_root):
        raise ValueError(f"{main_root} is the pull request's checkout or lies in it: refused")
    if not (main_root / BACKEND / "alembic.ini").is_file():
        raise ValueError(f"{main_root} holds no backend to receive the revisions: refused")
    copied = series_folders(pull_request) + python_packages(pull_request)
    for old_folder in series_folders(main_root) + python_packages(main_root):
        shutil.rmtree(main_root / old_folder)
    shutil.copy2(pull_request / BACKEND / "alembic.ini", main_root / BACKEND / "alembic.ini")
    for folder in copied:
        shutil.copytree(
            pull_request / folder,
            main_root / folder,
            ignore=NEVER_COPIED,
        )
    return copied


def main(arguments: list[str]) -> int:
    if len(arguments) != 2:
        sys.stderr.write("usage: python -m repo_checks.schema_overlay <pull request> <main>\n")
        return 2
    pull_request, main_checkout = Path(arguments[0]), Path(arguments[1])
    try:
        copied = overlay(pull_request, main_checkout)
    except ValueError as refusal:
        sys.stderr.write(f"schema overlay: {refusal}\n")
        return 1
    sys.stdout.write(
        f"schema overlay: {len(copied)} folders of revisions copied to {main_checkout}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
