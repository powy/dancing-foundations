"""Measure the time of one clone for each strategy of `CREATE DATABASE` (ADR-0031).

Run it against the test server, which `mise run services:test` starts:

    mise exec -- uv run --locked --directory backend python tests/measure_clones.py

ADR-0031 asks for the clone time per test of `WAL_LOG` and `FILE_COPY`, to be repeated when
the schema has grown. The two other measures it names, the run time of one test file and of
the whole suite, are read from `pytest`'s own report.
"""

import statistics
import sys
import time
from pathlib import Path

from alembic.config import Config
from database_clones import (
    CloneStrategy,
    WorkerTemplates,
    administrator,
    clone_database,
    drop_database,
)
from database_server import TestServer

from app.core.identifiers import new_random_identifier

CLONES_PER_STRATEGY = 40
STRATEGIES: tuple[CloneStrategy, ...] = ("WAL_LOG", "FILE_COPY")


def measure(server: TestServer, template: str, strategy: CloneStrategy) -> list[float]:
    seconds: list[float] = []
    with administrator(server) as connection:
        for _ in range(CLONES_PER_STRATEGY):
            name = f"test_clone_{new_random_identifier().hex}"
            started = time.perf_counter()
            clone_database(connection, server, template, name, strategy)
            seconds.append(time.perf_counter() - started)
            drop_database(connection, name)
    return seconds


def main() -> None:
    backend_root = Path(__file__).resolve().parent.parent
    server = TestServer()
    templates = WorkerTemplates(server, "measure", Config(str(backend_root / "alembic.ini")))
    try:
        template = templates.migrated_template()
        for strategy in STRATEGIES:
            seconds = measure(server, template, strategy)
            sys.stdout.write(
                f"{strategy}: {len(seconds)} clones, "
                f"median {1000 * statistics.median(seconds):.0f} ms, "
                f"mean {1000 * statistics.mean(seconds):.0f} ms, "
                f"max {1000 * max(seconds):.0f} ms\n"
            )
    finally:
        templates.close()


if __name__ == "__main__":
    main()
