"""Check `contract/behavior-cases.md` and that each `CASE-` in it has a passing test (CTR-R11, CTR-R13).

`check` reads the list alone: every identifier has an area of the closed list of ADR-0124, is
written once, and its line says where the rule comes from; a `CASE-` also says why HTTP cannot see
it. `coverage` adds the test reports (JUnit XML, one or more): each `CASE-` of the list needs a
passing test that carries its identifier, and no test may carry a `CASE-` the list does not have.
A backend writes the identifier of a test in the report's `req` property (the FastAPI backend's
conftest does it for `@pytest.mark.req`); the check does not depend on the backend's language,
only on its report, so it serves the other backends too: `--backend <name>` accepts the cases that
backend declares in its gap file, until their end date (CTR-R36).
"""

import re
import sys
import xml.etree.ElementTree as ET  # noqa: S405 - the reports are the repository's own test output
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from repo_checks.conformance_gaps import RefusedGapsError, declared_gaps

CASES_FILE = Path("contract/behavior-cases.md")
# The closed list of ADR-0124 rule 5: adding an area is a change to that record and to this line.
AREAS = (
    "AUTH",
    "SESSION",
    "ORG",
    "ITEMS",
    "FILES",
    "ERR",
    "LIST",
    "CONC",
    "STATIC",
    "EMAIL",
    "MOBILE",
    "OPS",
    "PRIV",
    "CONFIG",
    "PROC",
    "JOBS",
    "TXN",
    "DB",
    "HOOKS",
)
REQUIREMENT_PROPERTY = "req"
# A list line starts with its identifier in backticks; anything of this shape is read as an entry.
ENTRY = re.compile(r"^- `((?:CONF|CASE)-[^`]*)`")
IDENTIFIER = re.compile(r"(CONF|CASE)-([A-Z]+)-(\d{3})")
CASE_IN_REPORT = re.compile(r"CASE-[A-Z]+-\d{3}")


@dataclass(frozen=True)
class Entry:
    """One line of the list."""

    identifier: str
    line_number: int
    text: str


def entries(text: str) -> list[Entry]:
    """The lines of the list that start with an identifier."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = ENTRY.match(line)
        if match:
            found.append(Entry(match.group(1), number, line))
    return found


def case_identifiers(text: str) -> set[str]:
    """The `CASE-` identifiers the list holds."""
    return {entry.identifier for entry in entries(text) if entry.identifier.startswith("CASE-")}


def problems_in_entry(entry: Entry) -> list[str]:
    """What is wrong with one line: its identifier, its source, and for a `CASE-` its reason."""
    where = f"{CASES_FILE}:{entry.line_number}"
    shape = IDENTIFIER.fullmatch(entry.identifier)
    if shape is None:
        return [f"{where}: {entry.identifier} is not CONF-<AREA>-NNN or CASE-<AREA>-NNN"]
    problems = []
    if shape.group(2) not in AREAS:
        problems.append(f"{where}: {entry.identifier} has an area outside the list of ADR-0124")
    if "Source:" not in entry.text:
        problems.append(f"{where}: {entry.identifier} does not say its source (`Source: …`)")
    if shape.group(1) == "CASE" and "Not black-box:" not in entry.text:
        problems.append(f"{where}: {entry.identifier} does not say why it is not black-box")
    return problems


def problems_in_list(text: str) -> list[str]:
    """Every fault of the list itself: malformed lines, unknown areas, repeated identifiers."""
    found = entries(text)
    problems = [problem for entry in found for problem in problems_in_entry(entry)]
    seen: set[str] = set()
    for entry in found:
        if entry.identifier in seen:
            problems.append(f"{CASES_FILE}:{entry.line_number}: {entry.identifier} is repeated")
        seen.add(entry.identifier)
    return problems


def passing_case_tests(report: str) -> tuple[set[str], set[str]]:
    """The `CASE-` identifiers of the passing tests of a JUnit report, and of all its tests."""
    passing: set[str] = set()
    carried: set[str] = set()
    for test in ET.fromstring(report).iter("testcase"):  # noqa: S314 - see the import
        identifiers = {
            value
            for node in test.iter("property")
            if node.get("name") == REQUIREMENT_PROPERTY
            for value in CASE_IN_REPORT.findall(node.get("value", ""))
        }
        carried |= identifiers
        # A test that failed, errored or was skipped proves nothing.
        if not any(test.find(outcome) is not None for outcome in ("failure", "error", "skipped")):
            passing |= identifiers
    return passing, carried


def problems_in_coverage(
    text: str, reports: list[tuple[str, str]], declared_cases: frozenset[str] = frozenset()
) -> list[str]:
    """Each `CASE-` of the list without a passing test, and each test case not in the list.

    `reports` pairs a report's name with its text; a case is covered when any report has it.
    A case the backend declares as a gap needs no test.
    """
    listed = case_identifiers(text)
    passing: set[str] = set()
    carried: set[str] = set()
    for _, report in reports:
        passed, seen = passing_case_tests(report)
        passing |= passed
        carried |= seen
    problems = [
        f"{CASES_FILE}: {identifier} has no passing test"
        for identifier in sorted(listed - passing - declared_cases)
    ]
    problems += [
        f"a test carries {identifier}, which {CASES_FILE} does not list"
        for identifier in sorted(carried - listed)
    ]
    return problems


def check(root: Path) -> list[str]:
    """The faults of the list in the repository at `root`."""
    path = root / CASES_FILE
    if not path.is_file():
        return [f"missing: {CASES_FILE}"]
    return problems_in_list(path.read_text(encoding="utf-8"))


def check_coverage(
    root: Path, report_paths: list[Path], declared_cases: frozenset[str] = frozenset()
) -> list[str]:
    """The faults of the list, and of its coverage by the reports at `report_paths`."""
    problems = check(root)
    if problems:
        return problems
    reports = [(str(path), path.read_text(encoding="utf-8")) for path in report_paths]
    text = (root / CASES_FILE).read_text(encoding="utf-8")
    return problems_in_coverage(text, reports, declared_cases)


def check_coverage_of_backend(
    root: Path, backend: str, report_paths: list[Path], today: date
) -> list[str]:
    """The faults of the list and of its coverage, less the cases this backend declares as gaps."""
    try:
        gaps = declared_gaps(root, backend, today)
    except RefusedGapsError as refusal:
        return list(refusal.problems)
    return check_coverage(root, report_paths, gaps.cases)


def main(arguments: list[str], today: date) -> int:
    root = Path.cwd()
    match arguments:
        case ["check"]:
            problems = check(root)
        case ["coverage", "--backend", backend, report, *others]:
            reports = [Path(report), *map(Path, others)]
            problems = check_coverage_of_backend(root, backend, reports, today)
        case ["coverage", report, *others] if report != "--backend":
            problems = check_coverage(root, [Path(report), *map(Path, others)])
        case _:
            sys.stderr.write(
                "usage: python -m repo_checks.behavior_cases check"
                " | coverage [--backend <name>] <junit.xml>...\n"
            )
            return 2
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    # The one read of the clock: a gap holds until its end date.
    sys.exit(main(sys.argv[1:], datetime.now(UTC).date()))  # noqa: TID251
