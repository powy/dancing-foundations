"""The format of a pull request's title, description and report (ADR-0048).

The title and description become the merge commit on `main`. They are untrusted text: the
workflow passes them in environment variables, and nothing here runs or evaluates them.
"""

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from repo_checks.message_rules import TITLE, TOOL_ATTRIBUTION, TYPES

# Renovate writes its own descriptions, with release notes it copies (ADR-0038).
ACCOUNTS_EXEMPT_FROM_ATTRIBUTION = frozenset({"renovate[bot]"})

REPORTS_FOLDER = "docs/reports/"
# The folder's own documents are not reports.
DOCUMENTS_OF_THE_FOLDER = frozenset({"docs/reports/README.md", "docs/reports/_report-template.md"})
LINKED_REPORT = re.compile(r"docs/reports/[^\s()\[\]`'\"<>]+\.md")
# `docs/reports/<task ID>.md`, or `docs/reports/<CODE>/S<n>_<task ID>.md` for a spec slice.
REPORT_LOCATION = re.compile(
    r"docs/reports/(?:[A-Z][A-Z0-9]*/S[1-9][0-9]*_)?"
    r"(?P<task_id>(?P<moment>[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4})Z"
    r"_(?:[0-9]+|none)_[a-z0-9]+(?:-[a-z0-9]+)*)\.md"
)
MOMENT_FORMAT = "%Y-%m-%d-%H%M"
HEADER_FIELDS = ("Task ID", "Spec / slice", "Ticket", "PR", "Feature flag")

TITLE_PROBLEM = (
    "The PR title must look like 'type(scope): what this PR does', for example "
    f"'feat(items): add sorting'. Types: {TYPES}."
)
ATTRIBUTION_PROBLEM = (
    "Remove the tool attribution line (Co-Authored-By for a tool, 'Generated with…') "
    "from the title and description."
)


@dataclass(frozen=True)
class PullRequestText:
    """What a pull request says about itself, as GitHub gives it."""

    title: str
    description: str
    author: str


def problems_in_pull_request_text(text: PullRequestText) -> list[str]:
    """Return one sentence per rule the title and description break; none when they pass."""
    problems: list[str] = []
    if TITLE.fullmatch(text.title) is None:
        problems.append(TITLE_PROBLEM)
    signed_by_a_tool = TOOL_ATTRIBUTION.search(f"{text.title}\n{text.description}")
    if signed_by_a_tool and text.author not in ACCOUNTS_EXEMPT_FROM_ATTRIBUTION:
        problems.append(ATTRIBUTION_PROBLEM)
    return problems


def report_paths_linked_in(description: str) -> list[str]:
    """Return every path under `docs/reports/` the description names, in order, once each."""
    linked_paths: list[str] = []
    for linked_path in LINKED_REPORT.findall(description):
        if linked_path not in DOCUMENTS_OF_THE_FOLDER and linked_path not in linked_paths:
            linked_paths.append(linked_path)
    return linked_paths


def problems_in_report(report_path: str, report_text: str | None) -> list[str]:
    """Return what is wrong with a linked report; none when it follows the format.

    `report_path` is relative to the repository; `report_text` is the file's content, or
    `None` when the pull request holds no file at that path.
    """
    task_id = _task_id_of_report_at(report_path)
    if task_id is None:
        return [
            f"The report {report_path} must sit at docs/reports/<task ID>.md, or at "
            "docs/reports/<CODE>/S<n>_<task ID>.md for a spec slice, with a task ID like "
            "2026-12-04-0915Z_12_sorting: UTC date and time, a ticket number or 'none', "
            "a short summary in lowercase letters, digits and hyphens."
        ]
    if report_text is None:
        return [f"The description links {report_path}, which is not in the pull request."]
    return _problems_in_report_header(report_text, task_id)


def _task_id_of_report_at(report_path: str) -> str | None:
    """Return the task ID in the path, or `None` when the location or the ID is not valid."""
    location = REPORT_LOCATION.fullmatch(report_path)
    if location is None:
        return None
    try:
        datetime.strptime(location["moment"], MOMENT_FORMAT)  # noqa: DTZ007 (validity only)
    except ValueError:
        return None
    return location["task_id"]


def _problems_in_report_header(report_text: str, task_id: str) -> list[str]:
    lines = report_text.splitlines()
    problems: list[str] = []
    first_text_line = next((line for line in lines if line.strip()), "")
    if not first_text_line.startswith("# "):
        problems.append("The report must start with a '# <PR title>' line.")
    for field in HEADER_FIELDS:
        marker = f"- **{field}:**"
        values = [line.removeprefix(marker).strip() for line in lines if line.startswith(marker)]
        if not values:
            problems.append(f"The report's header has no '{marker}' line (see the template).")
        elif field == "Task ID" and values[0] != task_id:
            problems.append(f"The report's Task ID must be its file's: {task_id}.")
    return problems


def _report_text(repository_root: Path, report_path: str) -> str | None:
    # Only a path the location rule accepts is opened: it cannot leave the reports folder.
    if _task_id_of_report_at(report_path) is None:
        return None
    report_file = repository_root / report_path
    if not report_file.is_file():
        return None
    # A byte-order mark is not part of the text; bytes that are not UTF-8 are kept as
    # replacement characters, so the header check answers instead of a traceback.
    return report_file.read_text(encoding="utf-8-sig", errors="replace")


def main(environment: Mapping[str, str], repository_root: Path) -> int:
    """Check the pull request named by `TITLE`, `BODY` and `AUTHOR`; return the exit code.

    A missing variable is a failure: the check must never pass because it read nothing.
    """
    missing_variables = [name for name in ("TITLE", "BODY", "AUTHOR") if name not in environment]
    if missing_variables:
        sys.stderr.write(f"pull request text: {', '.join(missing_variables)} not given.\n")
        return 1
    text = PullRequestText(
        title=environment["TITLE"], description=environment["BODY"], author=environment["AUTHOR"]
    )
    problems = problems_in_pull_request_text(text)
    for report_path in report_paths_linked_in(text.description):
        problems.extend(problems_in_report(report_path, _report_text(repository_root, report_path)))
    for problem in problems:
        # `::error::` shows the sentence on the pull request's page, not only in the log.
        sys.stderr.write(f"::error::pull request text: {problem}\n")
    if problems:
        sys.stderr.write("See CONTRIBUTING.md.\n")
        return 1
    sys.stdout.write("The title, the description and the linked reports follow the format.\n")
    return 0


if __name__ == "__main__":
    # The one read of the environment: the entry point of a repository check, not the application.
    sys.exit(main(os.environ, Path.cwd()))  # noqa: TID251
