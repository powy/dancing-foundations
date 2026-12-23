"""The nightly security scan and the one issue it keeps (ADR-0078, point 4).

The scan is built switched off: a repository variable turns it on at the first deployment. The
first tests hold the workflow's file; the others, the decisions behind the issue, which are pure:
how the scans ended and the open issues give the calls to make. Nothing here calls GitHub.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from workflows import read_workflow

from repo_checks import ci_plan, nightly_scan
from repo_checks.nightly_scan import (
    ISSUE_BODY_LIMIT,
    ISSUE_TITLE,
    SCANS,
    ScanReport,
    issue_body,
    issue_calls,
    main,
    open_scan_issues,
    scan_outcomes,
    scan_reports,
)
from repo_checks.repo_settings import Call

REPOSITORY = "owner/project"
RUN_URL = "https://github.com/owner/project/actions/runs/7"
SWITCH = "${{ vars.NIGHTLY_SCAN == 'on' && github.ref == 'refs/heads/main' }}"

PASSED = ScanReport("Dependencies", has_passed=True, output="0 known vulnerabilities")
FAILED = ScanReport("Production image", has_passed=False, output="CVE-2026-0001 in example 1.0")


# --- The workflow ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def workflow(repository_root: Path) -> dict[Any, Any]:
    return read_workflow(repository_root / ".github" / "workflows" / "nightly-scan.yml")


def steps_running(job: dict[str, Any], command: str) -> list[dict[str, Any]]:
    return [step for step in job["steps"] if command in str(step.get("run", ""))]


def test_it_runs_each_night_and_by_hand_only(workflow: dict[Any, Any]) -> None:
    # PyYAML reads the key `on` as the boolean true.
    triggers = workflow[True]

    assert set(triggers) == {"schedule", "workflow_dispatch"}
    assert len(triggers["schedule"]) == 1
    minute, hour, *days = triggers["schedule"][0]["cron"].split()
    assert minute.isdigit()
    assert hour.isdigit()
    assert days == ["*", "*", "*"]


def test_nothing_runs_until_the_repository_variable_turns_it_on(workflow: dict[Any, Any]) -> None:
    jobs = workflow["jobs"]

    assert set(jobs) == {"scan", "report"}
    assert jobs["scan"]["if"] == SWITCH
    # The report follows a scan that failed or broke, never one that was switched off.
    assert jobs["report"]["needs"] == "scan"
    assert jobs["report"]["if"] == "${{ !cancelled() && needs.scan.result != 'skipped' }}"


@pytest.mark.parametrize("scan", ["dependencies", "image"])
def test_each_scan_is_the_command_of_the_pull_requests(workflow: dict[Any, Any], scan: str) -> None:
    job = workflow["jobs"]["scan"]
    steps = steps_running(job, f"mise run scan:{scan}")

    assert len(steps) == 1
    # Each scan runs even when another failed, and `bash` keeps the scanner's failure in a pipe.
    assert steps[0]["if"] == "${{ !cancelled() }}"
    assert steps[0]["shell"] == "bash"
    assert "continue-on-error" not in steps[0]
    # The names the report reads: the file of the output, and the outcome of the step.
    assert steps[0]["run"].splitlines() == [
        "mkdir -p nightly-scan",
        f"mise run scan:{scan} 2>&1 | tee nightly-scan/{scan}.txt",
    ]
    assert job["outputs"][scan] == f"${{{{ steps.{steps[0]['id']}.outcome }}}}"
    assert scan in SCANS


def test_the_image_is_built_before_it_is_scanned(workflow: dict[Any, Any]) -> None:
    builds = steps_running(workflow["jobs"]["scan"], "mise run build:image")
    commands = [str(step.get("run", "")) for step in workflow["jobs"]["scan"]["steps"]]
    build = next(i for i, command in enumerate(commands) if "mise run build:image" in command)
    scan = next(i for i, command in enumerate(commands) if "mise run scan:image" in command)

    assert build < scan
    # A finding in the dependencies must not hide those of the image.
    assert [step["if"] for step in builds] == ["${{ !cancelled() }}"]


def test_the_scanners_get_no_write_access_and_the_writing_job_runs_no_scanner(
    workflow: dict[Any, Any],
) -> None:
    jobs = workflow["jobs"]

    # The scanners are an attack surface of their own (ADR-0078, point 2).
    assert "permissions" not in jobs["scan"]
    assert "secrets." not in json.dumps(workflow["jobs"])
    assert "github.token" not in json.dumps(jobs["scan"])
    assert jobs["report"]["permissions"] == {"contents": "read", "issues": "write"}
    assert steps_running(jobs["report"], "mise run") == []
    assert len(steps_running(jobs["report"], "python -m repo_checks.nightly_scan")) == 1


def steps_using(job: dict[str, Any], action: str) -> list[dict[str, Any]]:
    return [step for step in job["steps"] if step.get("uses", "").startswith(f"{action}@")]


def test_what_a_failed_scan_printed_reaches_the_issue(workflow: dict[Any, Any]) -> None:
    uploads = steps_using(workflow["jobs"]["scan"], "actions/upload-artifact")
    downloads = steps_using(workflow["jobs"]["report"], "actions/download-artifact")
    report = steps_running(workflow["jobs"]["report"], "repo_checks.nightly_scan")[0]

    assert len(uploads) == len(downloads) == 1
    # Without it, the output is lost exactly when a scan found something.
    assert uploads[0]["if"] == "${{ !cancelled() }}"
    assert uploads[0]["with"]["name"] == downloads[0]["with"]["name"]
    assert uploads[0]["with"]["path"] == downloads[0]["with"]["path"] == "nightly-scan"
    assert report["run"].split()[-1] == "nightly-scan"
    assert report["env"]["NEEDS"] == "${{ toJSON(needs) }}"
    # An output that is lost all the same does not stop the issue: it says there is none.
    assert downloads[0]["continue-on-error"] is True


def test_it_is_never_part_of_the_pull_request_check(repository_root: Path) -> None:
    ci = read_workflow(repository_root / ".github" / "workflows" / "ci.yml")

    assert "nightly-scan" not in ci_plan.ALL_JOBS
    assert "nightly-scan" not in ci["jobs"]


# --- The issue -------------------------------------------------------------------------


def test_the_first_finding_opens_one_issue() -> None:
    calls = issue_calls(REPOSITORY, [], [PASSED, FAILED], RUN_URL)

    assert [(call.method, call.path) for call in calls] == [("POST", "repos/owner/project/issues")]
    assert calls[0].body == {
        "title": ISSUE_TITLE,
        "body": issue_body([PASSED, FAILED], RUN_URL),
    }


def test_the_next_finding_updates_the_open_issue_and_opens_no_other() -> None:
    calls = issue_calls(REPOSITORY, [12], [PASSED, FAILED], RUN_URL)

    assert [(call.method, call.path) for call in calls] == [
        ("PATCH", "repos/owner/project/issues/12")
    ]
    assert calls[0].body == {"body": issue_body([PASSED, FAILED], RUN_URL)}


def test_two_scans_that_pass_close_the_open_issue() -> None:
    calls = issue_calls(REPOSITORY, [12], [PASSED, PASSED], RUN_URL)

    assert [(call.method, call.path) for call in calls] == [
        ("PATCH", "repos/owner/project/issues/12")
    ]
    assert calls[0].body is not None
    assert calls[0].body["state"] == "closed"


def test_two_scans_that_pass_close_every_open_issue_of_the_scan() -> None:
    calls = issue_calls(REPOSITORY, [12, 15], [PASSED, PASSED], RUN_URL)

    assert [call.path.rpartition("/")[2] for call in calls] == ["12", "15"]


def test_two_scans_that_pass_with_no_open_issue_change_nothing() -> None:
    assert issue_calls(REPOSITORY, [], [PASSED, PASSED], RUN_URL) == []


def test_the_issue_is_the_one_the_workflow_opened_under_its_title() -> None:
    workflow_account = {"login": "github-actions[bot]"}
    issues: list[dict[str, Any]] = [
        {"number": 3, "title": "Another report", "user": workflow_account},
        {"number": 9, "title": ISSUE_TITLE, "user": workflow_account},
        {"number": 5, "title": ISSUE_TITLE, "user": workflow_account, "pull_request": {}},
        # Anyone may open an issue under the same title, or their account may be gone.
        {"number": 1, "title": ISSUE_TITLE, "user": {"login": "someone"}},
        {"number": 2, "title": ISSUE_TITLE, "user": None},
        {"number": 7, "title": ISSUE_TITLE, "user": workflow_account},
    ]

    # The oldest first: it is the one that is updated.
    assert open_scan_issues(issues) == [7, 9]


def test_the_issue_says_how_each_scan_ended_and_shows_the_findings_only() -> None:
    body = issue_body([PASSED, FAILED], RUN_URL)

    assert RUN_URL in body
    assert "Dependencies: passed" in body
    assert "Production image: failed" in body
    assert "CVE-2026-0001 in example 1.0" in body
    assert "0 known vulnerabilities" not in body


def test_a_scan_that_left_no_output_is_said_and_never_counts_as_passed() -> None:
    body = issue_body([ScanReport("Production image", has_passed=False, output=None)], RUN_URL)

    assert "Production image: failed" in body
    assert "no output" in body


def test_the_output_stays_inside_its_block() -> None:
    # The text comes from advisories and package names: it must not become Markdown.
    hostile = ScanReport("Dependencies", has_passed=False, output="a\n````\n@someone\n```\nb")

    body = issue_body([hostile], RUN_URL)

    fences = [line for line in body.splitlines() if re.fullmatch(r"`{5,}(text)?", line)]
    assert len(fences) == 2


def test_the_colors_of_the_terminal_are_removed() -> None:
    colored = ScanReport("Dependencies", has_passed=False, output="\x1b[31mERROR\x1b[0m failed")

    assert "ERROR failed" in issue_body([colored], RUN_URL)


def test_a_long_output_keeps_its_end_and_fits_the_limit_of_github() -> None:
    # The scanners print a summary first and the findings, or the error, last.
    long_output = "summary\n" + "row\n" * 60_000 + "the last finding"
    long_report = ScanReport("Dependencies", has_passed=False, output=long_output)

    body = issue_body([long_report, long_report], RUN_URL)

    assert len(body) <= ISSUE_BODY_LIMIT
    assert body.count("the last finding") == 2
    assert "summary" not in body
    assert "cut" in body


# --- Reading what the scan job left ----------------------------------------------------


def needs_with(outputs: dict[str, str]) -> str:
    return json.dumps({"scan": {"result": "failure", "outputs": outputs}})


def test_the_outcomes_are_read_from_the_needs_of_the_job() -> None:
    outcomes = scan_outcomes(needs_with({"dependencies": "success", "image": "failure"}))

    assert outcomes == {"dependencies": "success", "image": "failure"}


def test_a_scan_job_that_stopped_early_has_no_outcome() -> None:
    assert scan_outcomes('{"scan": {"result": "failure", "outputs": {}}}') == {}


@pytest.mark.parametrize("needs_text", ["", "[]", "{}", '{"scan": {}}'])
def test_unreadable_outcomes_are_an_error(needs_text: str) -> None:
    with pytest.raises(ValueError, match="NEEDS"):
        scan_outcomes(needs_text)


def test_only_a_success_counts_as_passed(tmp_path: Path) -> None:
    (tmp_path / "image.txt").write_text("CVE-2026-0001", encoding="utf-8")

    # No outcome for the dependencies: the job stopped before that scan.
    reports = scan_reports({"image": "failure"}, tmp_path)

    assert [(report.has_passed, report.output) for report in reports] == [
        (False, None),
        (False, "CVE-2026-0001"),
    ]
    for outcome in ("", "skipped", "cancelled"):
        reports = scan_reports({"dependencies": outcome, "image": outcome}, tmp_path)
        assert not any(report.has_passed for report in reports)
    both_passed = {"dependencies": "success", "image": "success"}
    assert all(report.has_passed for report in scan_reports(both_passed, tmp_path))


def test_the_command_sends_the_calls_for_what_the_scans_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[Call] = []
    monkeypatch.setattr(nightly_scan, "pages", lambda _arguments, _field: [])
    monkeypatch.setattr(nightly_scan, "send", sent.append)
    (tmp_path / "image.txt").write_text("CVE-2026-0001", encoding="utf-8")
    environment = {
        "NEEDS": needs_with({"dependencies": "success", "image": "failure"}),
        "REPOSITORY": REPOSITORY,
        "RUN_URL": RUN_URL,
    }

    assert main([str(tmp_path)], environment) == 0

    assert [(call.method, call.path) for call in sent] == [("POST", "repos/owner/project/issues")]
    assert sent[0].body is not None
    assert "CVE-2026-0001" in sent[0].body["body"]
