"""The frozen files of the queue's schema against the installed library (ADR-0053).

A library upgraded without its migration fails here: copy the library's new scripts, write the
migration that runs them (a `pre` script in one release, a `post` script in a later one), and
update `library-scripts.txt`.
"""

import importlib.metadata
from pathlib import Path

import procrastinate

QUEUE_SQL = Path(__file__).resolve().parent.parent / "migrations" / "app" / "queue_sql"
LIBRARY_SQL = Path(procrastinate.__file__).parent / "sql"
REVISION = next(
    (QUEUE_SQL.parent / "versions").glob("*_install_the_task_queue_schema.py")
).read_text(encoding="utf-8")


def library_scripts() -> list[str]:
    return sorted(
        str(path.relative_to(LIBRARY_SQL))
        for folder in ("migrations", "future_migrations")
        for path in (LIBRARY_SQL / folder).glob("*.sql")
    )


def test_the_migration_records_the_installed_library_version() -> None:
    version = importlib.metadata.version("procrastinate")

    assert f'PROCRASTINATE_VERSION = "{version}"' in REVISION


def test_the_frozen_schema_is_the_library_file_unchanged() -> None:
    assert (QUEUE_SQL / "schema.sql").read_bytes() == (LIBRARY_SQL / "schema.sql").read_bytes()


def test_every_script_of_the_library_is_recorded() -> None:
    recorded = (QUEUE_SQL / "library-scripts.txt").read_text(encoding="utf-8").split()

    assert library_scripts() == recorded, (
        "the library's SQL scripts changed: review them, freeze the new ones in a migration "
        "(ADR-0053), then update library-scripts.txt"
    )
