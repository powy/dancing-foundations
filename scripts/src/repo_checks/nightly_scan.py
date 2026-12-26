"""The one GitHub issue that lists what the nightly security scan finds (ADR-0078, point 4).

The job `report` of `.github/workflows/nightly-scan.yml` runs it after the scans. A scan that did
not pass is in the issue with the end of what it printed, whether it found something or broke: a
scanner that fails never counts as "no vulnerability" (ADR-0078, point 3). When every scan passes,
the open issue is closed.

The decisions are pure functions: how the scans ended and the open issues give the calls to make.
Reading GitHub and sending the calls are the edge, at the end of the module.
"""

import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from repo_checks.repo_settings import Call, pages, send

ISSUE_TITLE = "Nightly security scan: current findings"
# The account behind the workflow's token. Anyone may open an issue under the same title.
ISSUE_AUTHOR = "github-actions[bot]"
# GitHub refuses a longer body.
ISSUE_BODY_LIMIT = 65_536
# What the issue shows of each scan's output. Three of them and the text around fit the limit.
OUTPUT_LIMIT = 20_000
# The scans of the workflow's job, by the name of their output and of their file.
SCANS: Mapping[str, str] = {
    "dependencies": "Dependencies (`mise run scan:dependencies`)",
    "image": "Production image (`mise run scan:image`)",
    "exceptions": "Expiry dates of the exceptions (`repo_checks.exception_dates`)",
}
TERMINAL_COLOR = re.compile(r"\x1b\[[0-9;]*m")
SHORTEST_FENCE = 3
# A longer run of backticks is shortened, so the fence around the text stays short too.
LONGEST_BACKTICK_RUN = 20


@dataclass(frozen=True)
class ScanReport:
    """How one scan ended, and what it printed (None when nothing was kept)."""

    title: str
    has_passed: bool
    output: str | None


def _output_block(output: str) -> str:
    """The end of the output, where the scanners print the findings or the error, as plain text."""
    text = TERMINAL_COLOR.sub("", output).strip()
    text = re.sub(f"`{{{LONGEST_BACKTICK_RUN},}}", "`" * LONGEST_BACKTICK_RUN, text)
    note = ""
    if len(text) > OUTPUT_LIMIT:
        text = text[-OUTPUT_LIMIT:]
        note = "The beginning is cut; the run holds the whole output.\n\n"
    # A fence longer than any run of backticks in the text: nothing in it can close the block.
    longest_run = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(SHORTEST_FENCE, longest_run + 1)
    return f"{note}{fence}text\n{text}\n{fence}"


def _report_section(report: ScanReport) -> str:
    if report.has_passed:
        return f"## {report.title}: passed"
    details = (
        _output_block(report.output)
        if report.output
        else "The scan left no output: the run says where it stopped."
    )
    return f"## {report.title}: failed\n\n{details}"


def issue_body(reports: Sequence[ScanReport], run_url: str) -> str:
    """The whole text of the issue: each run replaces the previous one's."""
    introduction = (
        f"The last nightly scan of `main`: {run_url}\n\n"
        "A finding is fixed by updating or replacing the dependency, or accepted by an exception "
        "with a reason and an expiry date (ADR-0078). Each nightly run rewrites this text, and "
        "closes the issue when every scan passes."
    )
    return "\n\n".join([introduction, *(_report_section(report) for report in reports)])


def open_scan_issues(issues: Sequence[Mapping[str, Any]]) -> list[int]:
    """The numbers of the scan's issues among these, the oldest first."""
    return sorted(
        int(issue["number"])
        for issue in issues
        if issue["title"] == ISSUE_TITLE
        and (issue["user"] or {}).get("login") == ISSUE_AUTHOR
        and "pull_request" not in issue
    )


def issue_calls(
    repository: str, open_issues: Sequence[int], reports: Sequence[ScanReport], run_url: str
) -> list[Call]:
    """The calls that make the issue say how the last scans ended."""
    body = issue_body(reports, run_url)
    if all(report.has_passed for report in reports):
        return [
            Call(
                f"close the issue #{number}: every scan passed",
                "PATCH",
                f"repos/{repository}/issues/{number}",
                {"body": body, "state": "closed", "state_reason": "completed"},
            )
            for number in open_issues
        ]
    if open_issues:
        number = open_issues[0]
        return [
            Call(
                f"update the issue #{number}",
                "PATCH",
                f"repos/{repository}/issues/{number}",
                {"body": body},
            )
        ]
    return [
        Call(
            "open the issue",
            "POST",
            f"repos/{repository}/issues",
            {"title": ISSUE_TITLE, "body": body},
        )
    ]


def scan_outcomes(needs_text: str) -> dict[str, str]:
    """Parse the outputs of the job `scan` in GitHub's `needs` context: each scan's outcome."""
    try:
        outputs = json.loads(needs_text)["scan"]["outputs"]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise ValueError("NEEDS holds no outputs of the job `scan`") from error
    if not isinstance(outputs, dict):
        raise ValueError("NEEDS holds no outputs of the job `scan`")
    return {str(scan): str(outcome) for scan, outcome in outputs.items()}


def scan_reports(outcomes: Mapping[str, str], outputs_folder: Path) -> list[ScanReport]:
    """One report per scan; a scan with no outcome never ran, so it did not pass."""
    return [
        ScanReport(
            title=title,
            has_passed=outcomes.get(scan) == "success",
            output=_kept_output(outputs_folder / f"{scan}.txt"),
        )
        for scan, title in SCANS.items()
    ]


def _kept_output(output_file: Path) -> str | None:
    if not output_file.is_file():
        return None
    # The text comes from a scanner: a byte that is not UTF-8 must not stop the issue.
    return output_file.read_text(encoding="utf-8", errors="replace")


# Edge: `gh`, GitHub's command line client, with the token of the job.


def main(arguments: list[str], environment: Mapping[str, str]) -> int:
    """Bring the issue up to date, from the folder of the scans' outputs (the argument) and the
    variables `NEEDS`, `REPOSITORY` and `RUN_URL`."""
    if len(arguments) != 1:
        sys.stderr.write("usage: python -m repo_checks.nightly_scan <folder of the outputs>\n")
        return 2
    repository = environment["REPOSITORY"]
    reports = scan_reports(scan_outcomes(environment["NEEDS"]), Path(arguments[0]))
    issues = pages(
        [f"repos/{repository}/issues?state=open&creator={quote(ISSUE_AUTHOR)}&per_page=100"], None
    )
    calls = issue_calls(repository, open_scan_issues(issues), reports, environment["RUN_URL"])
    for call in calls:
        send(call)
        sys.stdout.write(f"{call.description}\n")
    if not calls:
        sys.stdout.write("Every scan passed and no issue is open: nothing to change.\n")
    return 0


if __name__ == "__main__":
    # The one read of the environment: the entry point of a repository check, not the application.
    sys.exit(main(sys.argv[1:], dict(os.environ)))  # noqa: TID251
