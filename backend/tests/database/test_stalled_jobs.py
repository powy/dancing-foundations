"""A stalled job is retried by its own task's limit, then given up as the task says (ADR-0052).

A job whose worker died is `doing` with the count of its attempts that ended: the attempt the
worker died in is one more.
"""

import pytest
from database_access import owner_query
from database_server import ClonedDatabase
from pydantic import BaseModel, ConfigDict
from stalled_jobs import job_state, stalled_job, sweep

from app.platform.tasks.api import TaskDefinition, TaskRun, register_task

pytestmark = [pytest.mark.database, pytest.mark.real_commit]


class LabelArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str


GIVEN_UP: list[str] = []
FAILING_LABEL = "cannot be given up"
ONE_RETRY = TaskDefinition(name="tests.stalled_one_retry", arguments=LabelArguments)
NO_RETRY = TaskDefinition(name="tests.stalled_no_retry", arguments=LabelArguments)

MANY_RETRIES = TaskDefinition(name="tests.stalled_many_retries", arguments=LabelArguments)


async def never_run(_: LabelArguments, __: TaskRun) -> None:
    raise AssertionError("no worker runs in these tests")


async def remember_give_up(arguments: LabelArguments) -> None:
    if arguments.label == FAILING_LABEL:
        raise RuntimeError("the database is away")
    GIVEN_UP.append(arguments.label)


register_task(ONE_RETRY, never_run, retries=1, give_up=remember_give_up)
register_task(NO_RETRY, never_run)
register_task(MANY_RETRIES, never_run, retries=50)


@pytest.fixture(autouse=True)
def _nothing_given_up() -> None:
    GIVEN_UP.clear()


@pytest.mark.req("CASE-JOBS-005")
def test_a_stalled_job_is_retried_until_its_task_s_last_attempt_then_given_up(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = stalled_job(cloned_database, ONE_RETRY.name, {"label": "first"}, earlier_attempts=0)
    last = stalled_job(cloned_database, ONE_RETRY.name, {"label": "last"}, earlier_attempts=1)

    outcome = sweep(cloned_database, monkeypatch)

    assert (outcome.retried, outcome.failed) == ((first,), (last,))
    assert job_state(cloned_database, first) == ("todo", 1)
    assert job_state(cloned_database, last) == ("failed", 2)
    assert GIVEN_UP == ["last"]


@pytest.mark.parametrize("name", [NO_RETRY.name, "tests.not_registered_here"])
def test_a_stalled_job_of_a_task_with_no_retries_or_unknown_keeps_the_sweep_s_own_limit(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # A dead worker is not a failure of the task: a purge cut by a deployment runs again.
    kept = stalled_job(cloned_database, name, {"label": "kept"}, earlier_attempts=2)
    ended = stalled_job(cloned_database, name, {"label": "ended"}, earlier_attempts=3)

    outcome = sweep(cloned_database, monkeypatch)

    assert (outcome.retried, outcome.failed) == ((kept,), (ended,))


def test_a_task_with_many_retries_does_not_kill_a_worker_that_many_times(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = stalled_job(cloned_database, MANY_RETRIES.name, {"label": "kept"}, earlier_attempts=9)
    ended = stalled_job(cloned_database, MANY_RETRIES.name, {"label": "end"}, earlier_attempts=10)

    outcome = sweep(cloned_database, monkeypatch)

    assert (outcome.retried, outcome.failed) == ((kept,), (ended,))


def test_a_give_up_that_fails_leaves_its_job_for_the_next_sweep_and_the_others_go_on(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    stuck = stalled_job(
        cloned_database, ONE_RETRY.name, {"label": FAILING_LABEL}, earlier_attempts=1
    )
    other = stalled_job(cloned_database, ONE_RETRY.name, {"label": "other"}, earlier_attempts=1)

    outcome = sweep(cloned_database, monkeypatch)

    assert (outcome.retried, outcome.failed) == ((), (other,))
    assert job_state(cloned_database, stuck) == ("doing", 1)


def test_a_given_up_job_with_arguments_its_task_cannot_read_still_ends(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreadable = stalled_job(cloned_database, ONE_RETRY.name, {"old": "form"}, earlier_attempts=1)

    outcome = sweep(cloned_database, monkeypatch)

    assert outcome.failed == (unreadable,)
    assert GIVEN_UP == []


def test_a_stalled_job_replaced_by_a_newer_one_ends_without_being_given_up(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The newer job does the work: nothing is lost, so the task has nothing to say.
    replaced = stalled_job(
        cloned_database,
        ONE_RETRY.name,
        {"label": "replaced"},
        earlier_attempts=0,
        queueing_lock="k",
    )
    owner_query(
        cloned_database,
        "INSERT INTO procrastinate_jobs (queue_name, task_name, args, status, queueing_lock)"  # noqa: S608
        f" VALUES ('default', '{ONE_RETRY.name}', '{{}}', 'todo', 'k')",
    )

    outcome = sweep(cloned_database, monkeypatch)

    assert outcome.failed == (replaced,)
    assert GIVEN_UP == []
