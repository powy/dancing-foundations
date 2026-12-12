"""Give the code of `main` the schema of a pull request, to run its tests against it (ADR-0075).

The deployed code runs against the new schema during a deployment, before it is replaced:
the tests of `main` must still pass on that schema. The schema is what the revisions build,
so the revisions of the pull request (`alembic.ini`, which names the series' folders, and every
`versions/` folder) replace those of the `main` checkout; its `env.py`, its models and its tests
stay. The tests of the migrations themselves belong to the pull request's code and are not run.
"""

import shutil
import sys
from pathlib import Path

BACKEND = Path("backend")
MIGRATIONS = BACKEND / "migrations"


def versions_folders(root: Path) -> list[Path]:
    """List the folders of revisions under a checkout, relative to it."""
    return sorted(
        folder.relative_to(root)
        for folder in (root / MIGRATIONS).glob("*/versions")
        if folder.is_dir()
    )


def overlay(pull_request: Path, main: Path) -> list[Path]:
    """Replace the revisions of `main` by those of `pull_request`; return the folders copied."""
    for old_folder in versions_folders(main):
        shutil.rmtree(main / old_folder)
    shutil.copy2(pull_request / BACKEND / "alembic.ini", main / BACKEND / "alembic.ini")
    copied = versions_folders(pull_request)
    for folder in copied:
        shutil.copytree(
            pull_request / folder,
            main / folder,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    return copied


def main(arguments: list[str]) -> int:
    if len(arguments) != 2:
        sys.stderr.write("usage: python -m repo_checks.schema_overlay <pull request> <main>\n")
        return 2
    pull_request, main_checkout = Path(arguments[0]), Path(arguments[1])
    copied = overlay(pull_request, main_checkout)
    sys.stdout.write(
        f"schema overlay: {len(copied)} series of revisions copied to {main_checkout}\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
