"""The status a job has outside the engine (CTR-R22, ADR-0123 point 3)."""

from datetime import UTC, datetime

import pytest
from procrastinate.jobs import Status

from app.platform.tasks.api import JobStatus, job_status, job_view
from app.platform.tasks.status import ENGINE_STATUSES

CREATED_AT = datetime(2026, 12, 15, 9, 20, tzinfo=UTC)


@pytest.mark.req("CTR-R22")
@pytest.mark.req("CASE-JOBS-004")
def test_every_status_of_the_engine_maps_to_one_of_the_five_words() -> None:
    assert set(ENGINE_STATUSES) == set(Status)
    assert {job_status(status) for status in Status} <= set(JobStatus)
    assert {status.value for status in JobStatus} == {
        "pending",
        "running",
        "succeeded",
        "failed",
        "canceled",
    }


@pytest.mark.req("CTR-R22")
@pytest.mark.parametrize(
    ("engine", "expected"),
    [
        ("todo", "pending"),
        ("doing", "running"),
        ("succeeded", "succeeded"),
        ("failed", "failed"),
        ("cancelled", "canceled"),
        ("aborting", "running"),
        ("aborted", "canceled"),
    ],
)
def test_the_engines_words_become_the_contracts(engine: str, expected: str) -> None:
    assert job_status(engine) == expected


@pytest.mark.req("CTR-R22")
def test_a_word_the_engine_does_not_have_is_refused() -> None:
    with pytest.raises(ValueError, match="stalled"):
        job_status("stalled")


@pytest.mark.req("CTR-R22")
def test_stalled_is_a_boolean_kept_only_on_a_running_job() -> None:
    running = job_view(job_id=7, engine_status="doing", stalled=True, created_at=CREATED_AT)
    waiting = job_view(job_id=8, engine_status="todo", stalled=True, created_at=CREATED_AT)

    assert running.stalled is True
    assert waiting.stalled is False
    assert (running.id, running.status) == ("7", JobStatus.RUNNING)
    assert running.created_at == CREATED_AT
