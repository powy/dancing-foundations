"""The list of behavior cases and the check that each `CASE-` has a passing test (CTR-R11, CTR-R13)."""

from datetime import date
from pathlib import Path

import pytest

from repo_checks import behavior_cases
from repo_checks.behavior_cases import (
    case_identifiers,
    check,
    check_coverage,
    problems_in_coverage,
    problems_in_list,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

GOOD_LIST = """\
- `CASE-JOBS-001`: A rollback leaves no job. Source: ADR-0053. Not black-box: no route shows jobs.
- `CONF-ERR-001`: An error is a problem document. Source: ADR-0083.
"""


def report(*tests: tuple[str, str, str]) -> str:
    """A JUnit report of tests given as (name, requirement identifiers, outcome element)."""
    cases = ""
    for name, identifiers, outcome in tests:
        properties = "".join(
            f'<property name="req" value="{identifier}"/>' for identifier in identifiers.split()
        )
        body = f"<properties>{properties}</properties>"
        if outcome:
            body += f"<{outcome} message='x'/>"
        cases += f'<testcase classname="t" name="{name}">{body}</testcase>'
    return f'<?xml version="1.0"?><testsuites><testsuite>{cases}</testsuite></testsuites>'


def test_the_committed_list_is_well_formed() -> None:
    assert check(REPOSITORY_ROOT) == []


@pytest.mark.req("CTR-R11")
def test_the_committed_list_covers_the_first_cases() -> None:
    text = (REPOSITORY_ROOT / "contract/behavior-cases.md").read_text(encoding="utf-8")

    assert {
        "CASE-JOBS-001",
        "CASE-JOBS-002",
        "CASE-JOBS-003",
        "CASE-TXN-001",
        "CASE-TXN-002",
    } <= case_identifiers(text)


@pytest.mark.req("CTR-R11")
def test_an_area_outside_the_closed_list_is_refused() -> None:
    problems = problems_in_list("- `CASE-QUEUE-001`: x. Source: y. Not black-box: z.\n")

    assert len(problems) == 1
    assert "CASE-QUEUE-001" in problems[0]
    assert "area" in problems[0]


@pytest.mark.req("CTR-R11")
def test_a_repeated_identifier_is_refused() -> None:
    line = "- `CONF-ERR-001`: x. Source: y.\n"

    problems = problems_in_list(line + line)

    assert len(problems) == 1
    assert "repeated" in problems[0]


@pytest.mark.req("CTR-R11")
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("- `CASE-JOBS-1`: x. Source: y. Not black-box: z.", "not CONF-<AREA>-NNN"),
        ("- `OTHER-JOBS-001`: x.", None),
        ("- `CASE-JOBS-001`: x. Not black-box: z.", "source"),
        ("- `CASE-JOBS-001`: x. Source: y.", "not black-box"),
    ],
)
def test_a_line_without_its_parts_is_refused(line: str, expected: str | None) -> None:
    problems = problems_in_list(line + "\n")

    if expected is None:
        assert problems == []  # not an identifier of the lists: another kind of line
    else:
        assert len(problems) == 1
        assert expected in problems[0]


@pytest.mark.req("CTR-R11")
def test_a_conf_line_needs_no_reason_to_be_out_of_the_suite() -> None:
    assert problems_in_list("- `CONF-ERR-001`: x. Source: y.\n") == []


@pytest.mark.req("CTR-R13")
def test_a_case_with_no_passing_test_fails_the_check() -> None:
    planted = report(("test_other", "CTR-R1", ""))

    problems = problems_in_coverage(GOOD_LIST, [("report.xml", planted)])

    assert problems == ["contract/behavior-cases.md: CASE-JOBS-001 has no passing test"]


@pytest.mark.req("CTR-R13")
@pytest.mark.parametrize("outcome", ["failure", "error", "skipped"])
def test_a_test_that_did_not_pass_does_not_count(outcome: str) -> None:
    unproven = report(("test_rollback", "CASE-JOBS-001", outcome))

    assert problems_in_coverage(GOOD_LIST, [("report.xml", unproven)]) != []


@pytest.mark.req("CTR-R13")
def test_a_passing_test_with_the_identifier_satisfies_the_check() -> None:
    passing = report(("test_rollback", "CTR-R11 CASE-JOBS-001", ""))

    assert problems_in_coverage(GOOD_LIST, [("report.xml", passing)]) == []


@pytest.mark.req("CTR-R13")
def test_the_reports_of_several_backends_add_up() -> None:
    first = report(("a", "CASE-JOBS-001", "failure"))
    second = report(("b", "CASE-JOBS-001", ""))

    assert problems_in_coverage(GOOD_LIST, [("one.xml", first), ("two.xml", second)]) == []


@pytest.mark.req("CTR-R13")
def test_a_test_naming_a_case_the_list_lacks_is_refused() -> None:
    stray = report(("a", "CASE-JOBS-001 CASE-JOBS-099", ""))

    problems = problems_in_coverage(GOOD_LIST, [("report.xml", stray)])

    assert problems == [
        "a test carries CASE-JOBS-099, which contract/behavior-cases.md does not list"
    ]


@pytest.mark.req("CTR-R13")
def test_the_command_reads_the_report_files(tmp_path: Path) -> None:
    contract = tmp_path / "contract"
    contract.mkdir()
    (contract / "behavior-cases.md").write_text(GOOD_LIST, encoding="utf-8")
    missing = tmp_path / "missing.xml"
    missing.write_text(report(("t", "CTR-R1", "")), encoding="utf-8")
    proven = tmp_path / "proven.xml"
    proven.write_text(report(("t", "CASE-JOBS-001", "")), encoding="utf-8")

    assert check_coverage(tmp_path, [missing]) != []
    assert check_coverage(tmp_path, [proven]) == []


@pytest.mark.req("CTR-R36")
def test_a_case_a_backend_declares_as_a_gap_needs_no_passing_test() -> None:
    planted = report(("test_other", "CTR-R1", ""))
    longer_list = GOOD_LIST + GOOD_LIST.replace("001", "002")

    problems = problems_in_coverage(
        longer_list, [("report.xml", planted)], frozenset({"CASE-JOBS-001"})
    )

    assert problems == ["contract/behavior-cases.md: CASE-JOBS-002 has no passing test"]


@pytest.mark.req("CTR-R36")
def test_the_coverage_of_a_backend_reads_its_gap_file_until_the_end_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for folder in ("contract", "backend-nest"):
        (tmp_path / folder).mkdir()
    (tmp_path / "contract/behavior-cases.md").write_text(GOOD_LIST, encoding="utf-8")
    (tmp_path / "report.xml").write_text(report(("t", "CTR-R1", "")), encoding="utf-8")
    (tmp_path / "backend-nest/conformance-gaps.toml").write_text(
        '[[gaps]]\ncase = "CASE-JOBS-001"\nreason = "Not built yet."\nexpires = 2027-03-02\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    of_nest = ["coverage", "--backend", "nest", "report.xml"]

    assert behavior_cases.main(of_nest, date(2027, 3, 1)) == 0
    assert behavior_cases.main(["coverage", "report.xml"], date(2027, 3, 1)) == 1
    capsys.readouterr()
    assert behavior_cases.main(of_nest, date(2027, 3, 2)) == 1
    assert "expired on 2027-03-02" in capsys.readouterr().err
    assert behavior_cases.main(["coverage", "--backend", "nest"], date(2027, 3, 1)) == 2


def test_the_areas_are_the_list_of_the_record() -> None:
    record = next((REPOSITORY_ROOT / "docs/adr").glob("0124-*.md")).read_text(encoding="utf-8")

    assert all(f"| `{area}` |" in record for area in behavior_cases.AREAS)
    assert len(behavior_cases.AREAS) == 19
