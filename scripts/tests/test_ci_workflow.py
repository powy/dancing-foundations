"""The CI workflow is wired to the plan and to the single required check (ADR-0037).

The decisions are taken by `repo_checks.ci_plan` and `repo_checks.ci_verdict`, which have
their own tests; these tests keep the workflow from bypassing them: a job added without
its condition, or left out of what the final check depends on, fails here.

The last tests hold rules every workflow follows: read access only, a runner image named
by version, and no second job that could pass for the required check.
"""

from pathlib import Path
from typing import Any

import pytest
from workflows import read_workflow, workflow_files

from repo_checks.ci_plan import ALL_JOBS
from repo_checks.ci_verdict import PLANNING_JOB

FINAL_CHECK = "checks"


def names_in(needs: object) -> set[str]:
    """Return the job names of a `needs` value, which GitHub accepts as a name or a list."""
    if isinstance(needs, str):
        return {needs}
    assert isinstance(needs, list)
    return {str(name) for name in needs}


@pytest.fixture
def ci_workflow(repository_root: Path) -> dict[Any, Any]:
    return read_workflow(repository_root / ".github" / "workflows" / "ci.yml")


@pytest.fixture
def ci_jobs(ci_workflow: dict[Any, Any]) -> dict[str, dict[str, Any]]:
    jobs = ci_workflow["jobs"]
    assert isinstance(jobs, dict)
    return jobs


def test_the_workflow_runs_on_pull_requests(ci_workflow: dict[Any, Any]) -> None:
    # YAML reads the key `on` as the boolean true.
    triggers = ci_workflow[True]

    assert set(triggers) == {"pull_request"}


def test_the_workflow_holds_the_planned_jobs_and_its_own_two(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    assert set(ci_jobs) == ALL_JOBS | {PLANNING_JOB, FINAL_CHECK}


@pytest.mark.parametrize("job_name", sorted(ALL_JOBS))
def test_a_planned_job_starts_only_when_the_plan_lists_it(
    ci_jobs: dict[str, dict[str, Any]], job_name: str
) -> None:
    job = ci_jobs[job_name]

    assert names_in(job["needs"]) == {PLANNING_JOB}
    assert job["if"] == (
        f"${{{{ contains(fromJSON(needs.{PLANNING_JOB}.outputs.jobs), '{job_name}') }}}}"
    )


def test_the_database_job_builds_the_template_from_scratch_and_keeps_the_server_log(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    steps = ci_jobs["database"]["steps"]
    run_lines = [str(step.get("run", "")) for step in steps]
    uses = [str(step.get("uses", "")) for step in steps]
    log_steps = [step for step in steps if "logs" in str(step.get("run", ""))]

    # A runner starts without a database (the test server keeps its data in memory), and no
    # step restores one: the migrated template is built by the tests themselves (ADR-0031).
    assert "mise run test" in run_lines
    assert not [name for name in uses if "cache" in name]
    # The comparison of a backend's schema with the contract's needs the same server (ADR-0121).
    assert "mise run test:schema-compare" in run_lines
    # Clone errors appear in the server's log, not in pytest's output, and the log is kept
    # even when the tests fail.
    (log_step,) = log_steps
    assert log_step["if"] == "${{ always() }}"
    assert any(name.startswith("actions/upload-artifact@") for name in uses)
    upload = next(step for step in steps if str(step.get("uses", "")).startswith("actions/upload"))
    assert upload["if"] == "${{ always() }}"


def test_the_planning_job_always_runs(ci_jobs: dict[str, dict[str, Any]]) -> None:
    planning_job = ci_jobs[PLANNING_JOB]

    assert "if" not in planning_job
    assert "needs" not in planning_job


def test_the_planning_job_lists_every_changed_path_or_fails(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    steps = ci_jobs[PLANNING_JOB]["steps"]
    checkouts = [
        step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    listings = [step for step in steps if "repo_checks.ci_plan" in str(step.get("run", ""))]

    assert len(checkouts) == 1
    # The merge commit and its parents: the first parent is the base branch.
    assert checkouts[0]["with"]["fetch-depth"] == 2
    assert len(listings) == 1
    # `--no-renames`: a moved file is listed under its old path too.
    assert "git diff --no-renames --name-only -z HEAD^1 HEAD" in listings[0]["run"]
    # Written out, `shell: bash` runs with `pipefail`: a failing `git diff` fails the step.
    assert listings[0]["shell"] == "bash"


def test_no_job_or_step_reports_a_failure_as_a_success(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    jobs_that_continue = [name for name, job in ci_jobs.items() if "continue-on-error" in job]
    steps_that_continue = [
        f"{name}: {step.get('name')}"
        for name, job in ci_jobs.items()
        for step in job["steps"]
        if "continue-on-error" in step
    ]

    assert jobs_that_continue == []
    assert steps_that_continue == []


def test_the_final_check_always_runs_and_depends_on_every_other_job(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    final_check = ci_jobs[FINAL_CHECK]

    # Without `always()`, GitHub skips the check when a job it depends on fails, and a
    # skipped required check counts as passed.
    assert final_check["if"] == "${{ always() }}"
    assert names_in(final_check["needs"]) == set(ci_jobs) - {FINAL_CHECK}


def test_the_final_check_reads_the_results_and_the_plan_from_github(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    steps_reading_the_results = [
        step for step in ci_jobs[FINAL_CHECK]["steps"] if "NEEDS" in step.get("env", {})
    ]

    assert len(steps_reading_the_results) == 1
    assert steps_reading_the_results[0]["env"] == {
        "NEEDS": "${{ toJSON(needs) }}",
        "JOBS": f"${{{{ needs.{PLANNING_JOB}.outputs.jobs }}}}",
    }
    assert "repo_checks.ci_verdict" in steps_reading_the_results[0]["run"]


def test_the_final_check_refuses_two_records_with_the_same_number(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    # In the job that runs for every change and again on the merge queue's draft: two
    # pull requests that take the same number are both green alone (ADR-0005).
    steps_checking_the_numbers = [
        step
        for step in ci_jobs[FINAL_CHECK]["steps"]
        if "python -m repo_checks.record_numbers docs/adr" in str(step.get("run", ""))
    ]

    assert len(steps_checking_the_numbers) == 1
    # It runs even when the results of the other jobs already failed the check.
    assert steps_checking_the_numbers[0]["if"] == "${{ always() }}"


def test_every_workflow_asks_for_read_access_only(repository_root: Path) -> None:
    permissions_by_workflow = {
        workflow_file.name: read_workflow(workflow_file).get("permissions")
        for workflow_file in workflow_files(repository_root)
    }

    assert "ci.yml" in permissions_by_workflow
    wider_permissions = {
        name: permissions
        for name, permissions in permissions_by_workflow.items()
        if permissions != {"contents": "read"}
    }
    assert wider_permissions == {}


def test_only_two_jobs_widen_their_own_permissions(repository_root: Path) -> None:
    jobs_with_permissions = [
        f"{workflow_file.name}: {job_name}"
        for workflow_file in workflow_files(repository_root)
        for job_name, job in read_workflow(workflow_file)["jobs"].items()
        if "permissions" in job
    ]

    # One sends its results to GitHub, the other keeps the issue of the nightly scan;
    # `test_codeql_workflow.py` and `test_nightly_scan.py` say what each may do.
    assert jobs_with_permissions == ["codeql.yml: analyze", "nightly-scan.yml: report"]


def test_no_other_workflow_holds_a_job_with_the_name_of_the_required_check(
    repository_root: Path,
) -> None:
    # The merge rules require the check by its name: a job of the same name elsewhere
    # could pass in its place.
    workflows_with_the_name = [
        workflow_file.name
        for workflow_file in workflow_files(repository_root)
        for job_name, job in read_workflow(workflow_file)["jobs"].items()
        if FINAL_CHECK in {job_name, job.get("name")}
    ]

    assert workflows_with_the_name == ["ci.yml"]


def test_every_job_names_its_runner_image_by_version(repository_root: Path) -> None:
    # `ubuntu-latest` moves to a new image on GitHub's schedule, not on the project's.
    runner_by_job = {
        f"{workflow_file.name}: {job_name}": str(job["runs-on"])
        for workflow_file in workflow_files(repository_root)
        for job_name, job in read_workflow(workflow_file)["jobs"].items()
    }

    assert runner_by_job
    moving_runners = {
        job: runner for job, runner in runner_by_job.items() if runner.endswith("-latest")
    }
    assert moving_runners == {}


def test_the_migrations_job_compares_with_the_first_parent_of_the_merge(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    steps = ci_jobs["migrations"]["steps"]
    checkout = next(
        step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    lint = next(step for step in steps if step.get("run") == "mise run lint:migrations")

    # The merge and its parents: the first parent is the base branch, the commit the revisions
    # of the pull request start from.
    assert checkout["with"]["fetch-depth"] == 2
    assert lint["env"] == {"BASE": "HEAD^1"}


def test_the_compatibility_job_runs_main_on_the_schema_of_the_pull_request(
    ci_jobs: dict[str, dict[str, Any]],
) -> None:
    steps = ci_jobs["compatibility"]["steps"]
    checkout = next(
        step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    main_step = next(step for step in steps if "git worktree add" in str(step.get("run", "")))
    run_step = next(step for step in steps if "test:main-on-new-schema" in str(step.get("run", "")))

    assert checkout["with"]["fetch-depth"] == 2
    # `main` is the first parent of the merge, in a folder of its own.
    assert "HEAD^1" in main_step["run"]
    assert main_step["env"] == run_step["env"] == {"MAIN_CHECKOUT": "${{ runner.temp }}/main"}
    # Before the first backend reaches `main`, there is nothing to run, and the job passes.
    assert "backend/pyproject.toml" in run_step["run"]
