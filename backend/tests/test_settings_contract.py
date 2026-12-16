"""`contract/settings.md` and the settings model say the same thing, and a log line follows it.

The file is the backend-neutral list (ADR-0123, CTR-R19, CTR-R20): this test is the one that keeps
the FastAPI backend honest against it, in both directions.
"""

import io
import json
import logging
import re
from collections.abc import Iterator
from enum import Enum
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.logs import configure_logging

SETTINGS_FILE = Path(__file__).parents[2] / "contract" / "settings.md"
# A setting that is not read from the environment: `load_settings` computes it.
NOT_FROM_THE_ENVIRONMENT = frozenset({"enabled_flags"})
FRAMEWORK_WORDS = (
    "UVICORN",
    "FASTAPI",
    "STARLETTE",
    "SQLALCHEMY",
    "PYDANTIC",
    "ALEMBIC",
    "PROCRASTINATE",
    "PSYCOPG",
    "PYTHON",
)


def table_after(heading: str) -> list[list[str]]:
    """The cells of each row of the first table under `## <heading>`, without the header."""
    text = SETTINGS_FILE.read_text(encoding="utf-8")
    section = text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
    rows = [
        [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
        for line in section.splitlines()
        if line.startswith("|")
    ]
    return rows[2:]


def environment_name(field_name: str) -> str:
    field = Settings.model_fields[field_name]
    alias = field.validation_alias
    return alias if isinstance(alias, str) else f"APP_{field_name.upper()}"


def rendered_default(value: object) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, tuple):
        return ",".join(str(piece) for piece in value)
    return str(value)


def model_settings() -> dict[str, str]:
    """Environment variable name to its default, as the file writes it."""
    return {
        environment_name(name): rendered_default(field.default)
        for name, field in Settings.model_fields.items()
        if name not in NOT_FROM_THE_ENVIRONMENT
    }


def listed_settings() -> dict[str, str]:
    return {row[0]: row[2] for row in table_after("Environment variables")}


@pytest.mark.req("CTR-R19")
def test_every_variable_the_model_reads_is_listed_and_every_listed_one_is_read() -> None:
    read = set(model_settings())
    listed = set(listed_settings())

    assert read - listed == set(), "read but not in contract/settings.md"
    assert listed - read == set(), "in contract/settings.md but not read"


@pytest.mark.req("CTR-R19")
def test_a_listed_default_is_the_models_default() -> None:
    assert listed_settings() == model_settings()


@pytest.mark.req("CTR-R19")
def test_a_listed_variable_has_a_known_type_and_a_meaning_and_is_listed_once() -> None:
    rows = table_after("Environment variables")
    types = {"text", "integer", "number", "boolean", "list", "path", "url", "enum"}

    assert len({row[0] for row in rows}) == len(rows)
    assert all(row[1] in types and row[3] for row in rows)


@pytest.mark.req("CTR-R19")
def test_no_variable_name_carries_a_framework_word() -> None:
    names = [*listed_settings(), *model_settings()]

    assert [n for n in names if any(word in n for word in FRAMEWORK_WORDS)] == []
    assert all(re.fullmatch(r"[A-Z][A-Z0-9_]*", name) for name in names)


@pytest.fixture
def output() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging("DEBUG", stream)
    yield stream
    root = logging.getLogger()
    for handler in list(root.handlers):
        if handler.get_name() == "app-json":
            root.removeHandler(handler)


@pytest.mark.req("CTR-R20")
def test_a_real_log_line_carries_the_required_keys(output: io.StringIO) -> None:
    required = [row[0] for row in table_after("Log lines")]
    assert required == ["timestamp", "level", "message", "request_id", "trace_id", "span_id"]

    logging.getLogger("app.test").info("an event")

    [line] = [json.loads(text) for text in output.getvalue().splitlines()]
    assert set(required) <= set(line)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z", line["timestamp"])
    assert line["level"] == "INFO"
