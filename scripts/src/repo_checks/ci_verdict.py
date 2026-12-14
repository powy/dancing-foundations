"""The result of the single required check, from the results of the other jobs (ADR-0037).

A required check that is skipped counts as passed, so the check always runs, whatever
the other jobs did. It then reads each result itself: every job must have succeeded, or
have been skipped because the change did not need it.
"""

import json
import os
import sys

# The job that lists the jobs to run. It always runs, and nothing is known without it.
PLANNING_JOB = "changes"
KNOWN_RESULTS = frozenset({"success", "failure", "cancelled", "skipped"})


class UnreadableValueError(ValueError):
    """A value GitHub gives the check does not have the expected form."""


def problems_in_job_results(
    result_by_job: dict[str, str], jobs_the_change_needs: frozenset[str]
) -> list[str]:
    """Return one sentence per job whose result does not allow a merge; none means green.

    `result_by_job` holds GitHub's result for each job the check depends on: `success`,
    `failure`, `cancelled` or `skipped`.
    """
    problems: list[str] = []
    planning_result = result_by_job.get(PLANNING_JOB)
    if planning_result != "success":
        problems.append(
            f"The job `{PLANNING_JOB}`, which lists the jobs to run, ended as "
            f"{planning_result or 'unknown'}: nothing can be trusted without it."
        )
    for job in sorted(jobs_the_change_needs - result_by_job.keys()):
        problems.append(
            f"The change needs the job `{job}`, but the final check does not depend on it: "
            "add it to the check's `needs`."
        )
    for job, result in sorted(result_by_job.items()):
        if job == PLANNING_JOB:
            continue
        if result not in KNOWN_RESULTS:
            problems.append(
                f"The job `{job}` ended as {result}, a result this check does not know."
            )
        elif result in {"failure", "cancelled"}:
            problems.append(f"The job `{job}` ended as {result}.")
        elif result == "skipped" and job in jobs_the_change_needs:
            problems.append(f"The job `{job}` was skipped although the change needs it.")
    return problems


def _results_from_needs(needs_text: str) -> dict[str, str]:
    """Parse GitHub's `needs` context, written by `toJSON(needs)`."""
    try:
        needs = json.loads(needs_text)
    except json.JSONDecodeError as error:
        raise UnreadableValueError("NEEDS is not JSON") from error
    if not isinstance(needs, dict):
        raise UnreadableValueError("NEEDS is not an object")
    result_by_job: dict[str, str] = {}
    for job, details in needs.items():
        result = details.get("result") if isinstance(details, dict) else None
        if not isinstance(result, str):
            raise UnreadableValueError(f"NEEDS holds no result for the job `{job}`")
        result_by_job[str(job)] = result
    return result_by_job


def _planned_jobs(jobs_text: str) -> frozenset[str]:
    """Parse the JSON list of job names written by `repo_checks.ci_plan`."""
    try:
        jobs = json.loads(jobs_text)
    except json.JSONDecodeError as error:
        raise UnreadableValueError("JOBS is not JSON") from error
    if not isinstance(jobs, list) or not all(isinstance(job, str) for job in jobs):
        raise UnreadableValueError("JOBS is not a list of job names")
    return frozenset(jobs)


def main(environment: dict[str, str]) -> int:
    """Read `NEEDS` (GitHub's `needs` context as JSON) and `JOBS` (the planned jobs as a
    JSON list) from the environment; print the problems and return the exit code.

    Text that cannot be read as these two values is a problem, never a pass.
    """
    try:
        result_by_job = _results_from_needs(environment.get("NEEDS", ""))
        jobs_the_change_needs = _planned_jobs(environment.get("JOBS", ""))
    except UnreadableValueError as error:
        sys.stderr.write(f"checks: {error}.\n")
        return 1
    problems = problems_in_job_results(result_by_job, jobs_the_change_needs)
    for problem in problems:
        sys.stderr.write(f"checks: {problem}\n")
    if not problems:
        ran = sorted(job for job, result in result_by_job.items() if result == "success")
        sys.stdout.write(f"checks: every job the change needs succeeded ({', '.join(ran)}).\n")
    return 1 if problems else 0


if __name__ == "__main__":
    # The one read of the environment: the entry point of a repository check, not the application.
    sys.exit(main(dict(os.environ)))  # noqa: TID251
