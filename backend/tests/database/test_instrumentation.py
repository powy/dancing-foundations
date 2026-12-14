"""SQL spans hold the statement with its placeholders and no bound value (ADR-0050)."""

import asyncio

import pytest
import sqlalchemy as sa
from database_server import ClonedDatabase
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.core.database import create_database_engine
from app.core.telemetry import instrument_engine

pytestmark = [pytest.mark.database]

MARKER = "bound-value-marker-77"


def test_a_query_is_one_span_without_the_value_it_was_given(
    cloned_database: ClonedDatabase, spans: InMemorySpanExporter
) -> None:
    settings = Settings(
        environment=Environment.TEST, database_url=SecretStr(cloned_database.application_url)
    )

    async def query() -> None:
        engine = create_database_engine(settings)
        instrument_engine(engine)
        try:
            async with engine.connect() as connection:
                await connection.execute(sa.text("SELECT :value AS marker"), {"value": MARKER})
        finally:
            await engine.dispose()

    asyncio.run(query())

    recorded = [span for span in spans.get_finished_spans() if "SELECT" in repr(span.attributes)]
    assert len(recorded) == 1
    assert MARKER not in repr(dict(recorded[0].attributes or {}))
    assert MARKER not in recorded[0].name


def test_a_second_engine_in_the_same_process_is_traced_too(
    cloned_database: ClonedDatabase, spans: InMemorySpanExporter
) -> None:
    settings = Settings(
        environment=Environment.TEST, database_url=SecretStr(cloned_database.application_url)
    )

    async def query() -> None:
        engine = create_database_engine(settings)
        instrument_engine(engine)
        try:
            async with engine.connect() as connection:
                await connection.execute(sa.text("SELECT 1 AS second"))
        finally:
            await engine.dispose()

    asyncio.run(query())
    spans.clear()
    asyncio.run(query())

    assert any("second" in repr(span.attributes) for span in spans.get_finished_spans())


def test_a_failed_query_leaves_the_database_error_out_of_the_span(
    cloned_database: ClonedDatabase, spans: InMemorySpanExporter
) -> None:
    settings = Settings(
        environment=Environment.TEST, database_url=SecretStr(cloned_database.application_url)
    )

    async def query() -> None:
        engine = create_database_engine(settings)
        instrument_engine(engine)
        try:
            async with engine.connect() as connection:
                # PostgreSQL's error text repeats the submitted value.
                await connection.execute(
                    sa.text("SELECT CAST(:value AS integer)"), {"value": MARKER}
                )
        finally:
            await engine.dispose()

    with pytest.raises(sa.exc.DBAPIError) as error:
        asyncio.run(query())

    assert "[SQL parameters hidden" in str(error.value)
    failed = [span for span in spans.get_finished_spans() if "CAST" in repr(span.attributes)]
    assert len(failed) == 1
    assert MARKER not in repr(failed[0].status) + repr(failed[0].events)
    assert MARKER not in repr(dict(failed[0].attributes or {}))
