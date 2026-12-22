"""The health report's rendering and its partial results (ADR-0074)."""

import asyncio
import json

from sqlalchemy.ext.asyncio import create_async_engine

from app.health_report import Check, HealthReport, attempt, check_orphan_objects, render


def test_the_report_shows_the_count_of_orphan_objects_in_both_forms() -> None:
    report = HealthReport((Check("orphan_objects", ok=True, detail="4 objects scanned", value=3),))

    assert "orphan_objects: 4 objects scanned (3)" in render(report, as_json=False)
    assert json.loads(render(report, as_json=True)) == {
        "ok": True,
        "checks": [
            {"name": "orphan_objects", "ok": True, "detail": "4 objects scanned", "value": 3}
        ],
    }


def test_a_check_that_failed_makes_the_report_not_ok() -> None:
    report = HealthReport((Check("database", ok=False, detail="does not answer"),))

    assert not report.ok
    assert render(report, as_json=False).endswith("NOT healthy")


def test_without_a_storage_there_is_nothing_to_count_and_nothing_wrong() -> None:
    engine = create_async_engine("postgresql+psycopg://nobody@localhost/none")

    check = asyncio.run(check_orphan_objects(engine, None))

    assert (check.ok, check.value) == (True, None)


def test_a_check_that_raises_is_a_failed_line_naming_only_the_class_of_the_error() -> None:
    async def broken() -> Check:
        message = "connection refused, detail with a private value: s3cr3t-value"
        raise ConnectionError(message)

    check = asyncio.run(attempt("database", broken))

    assert (check.name, check.ok, check.value) == ("database", False, None)
    assert "ConnectionError" in check.detail
    assert "s3cr3t-value" not in check.detail
