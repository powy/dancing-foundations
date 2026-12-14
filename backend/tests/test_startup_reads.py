"""Reading the code's series from migration files, and the readiness probe's timeout (ADR-0080)."""

import asyncio
import socket
import time
from pathlib import Path

from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.core.database import create_database_engine
from app.core.readiness import database_answers
from app.core.schema_check import CodeSeries
from app.core.startup import load_code_series

REVISION = '''"""{name}"""

revision = "{revision}"
down_revision = {parent}
branch_labels = {labels}
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
'''


def write_series(folder: Path) -> Path:
    versions = folder / "migrations" / "versions"
    versions.mkdir(parents=True)
    (folder / "migrations" / "script.py.mako").write_text("", encoding="utf-8")
    for name, revision, parent, labels in (
        ("one", "a1", "None", '("app",)'),
        ("two", "a2", '"a1"', "None"),
        ("three", "a3", '"a2"', "None"),
        ("other", "u1", "None", '("auth",)'),
    ):
        (versions / f"{name}.py").write_text(
            REVISION.format(name=name, revision=revision, parent=parent, labels=labels),
            encoding="utf-8",
        )
    config = folder / "alembic.ini"
    config.write_text(
        f"[alembic]\npath_separator = os\nscript_location = {folder / 'migrations'}\nversion_locations = {versions}\n",
        encoding="utf-8",
    )
    return config


def test_every_revision_of_a_series_is_read_with_its_head(tmp_path: Path) -> None:
    series = load_code_series(write_series(tmp_path))

    assert series == (
        CodeSeries("app", frozenset({"a1", "a2", "a3"}), head="a3"),
        CodeSeries("auth", frozenset({"u1"}), head="u1"),
    )


def test_a_database_that_accepts_the_connection_and_never_answers_is_not_ready() -> None:
    # A server that accepts and stays silent: the probe must fail within its timeout.
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen()
        port = silent.getsockname()[1]
        settings = Settings(
            environment=Environment.TEST,
            database_url=SecretStr(f"postgresql+psycopg://app_user:unused@127.0.0.1:{port}/app"),
        )

        async def probe() -> bool:
            engine = create_database_engine(settings)
            try:
                return await database_answers(engine, 0.3)
            finally:
                await engine.dispose()

        started = time.monotonic()
        answered = asyncio.run(probe())
        elapsed = time.monotonic() - started

    assert answered is False
    assert elapsed < 3
