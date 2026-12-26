"""What a backend declares it does not do yet, and for how long (ADR-0125, CTR-R36)."""

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest

from repo_checks.conformance_gaps import (
    DeclaredGaps,
    Gap,
    RefusedGapsError,
    declared_gaps,
    parse_gaps,
    skipping_pattern,
)

TODAY = date(2027, 3, 1)
GAPS = """\
[[gaps]]
operation = "items_list"
reason = "The items come after the accounts."
expires = 2027-03-02

[[gaps]]
case = "CONF-ITEMS-001"
reason = "The items come after the accounts."
expires = 2027-06-01

[[gaps]]
table = "items"
reason = "The items come after the accounts."
expires = 2027-06-01
"""


def write_gaps(root: Path, backend: str, text: str) -> None:
    folder = root / f"backend-{backend}"
    folder.mkdir()
    (folder / "conformance-gaps.toml").write_text(text, encoding="utf-8")


def problems_of(text: str) -> tuple[str, ...]:
    with pytest.raises(RefusedGapsError) as refusal:
        parse_gaps(text)
    return refusal.value.problems


@pytest.mark.req("CTR-R36")
def test_a_gap_names_one_thing_with_a_reason_and_an_end_date() -> None:
    assert parse_gaps(GAPS)[0] == Gap(
        kind="operation",
        name="items_list",
        reason="The items come after the accounts.",
        expires=date(2027, 3, 2),
    )
    assert [gap.kind for gap in parse_gaps(GAPS)] == ["operation", "case", "table"]


@pytest.mark.req("CTR-R36")
def test_a_reader_gets_the_names_of_each_kind(tmp_path: Path) -> None:
    write_gaps(tmp_path, "nest", GAPS)

    assert declared_gaps(tmp_path, "nest", TODAY) == DeclaredGaps(
        cases=frozenset({"CONF-ITEMS-001"}),
        operations=frozenset({"items_list"}),
        tables=frozenset({"items"}),
    )


@pytest.mark.req("CTR-R36")
def test_a_backend_with_no_gap_file_declares_nothing(tmp_path: Path) -> None:
    write_gaps(tmp_path, "nest", GAPS)

    assert declared_gaps(tmp_path, "fastapi", TODAY) == DeclaredGaps()


@pytest.mark.req("CTR-R36")
def test_the_reference_cannot_declare_a_gap(tmp_path: Path) -> None:
    write_gaps(tmp_path, "fastapi", GAPS)

    with pytest.raises(RefusedGapsError, match=r"backend-fastapi/conformance-gaps\.toml"):
        declared_gaps(tmp_path, "fastapi", TODAY)


@pytest.mark.req("CTR-R36")
def test_a_gap_fails_from_its_end_date_on(tmp_path: Path) -> None:
    # The date is the first day the gap no longer holds, as for a security exception (ADR-0078).
    write_gaps(tmp_path, "nest", GAPS)

    with pytest.raises(RefusedGapsError) as refusal:
        declared_gaps(tmp_path, "nest", date(2027, 3, 2))

    [problem] = refusal.value.problems
    assert "backend-nest/conformance-gaps.toml" in problem
    assert "items_list" in problem
    assert "2027-03-02" in problem


@pytest.mark.req("CTR-R36")
@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ('case = "CONF-ERR-001"\nexpires = 2027-06-01', "reason"),
        ('case = "CONF-ERR-001"\nreason = " "\nexpires = 2027-06-01', "reason"),
        ('case = "CONF-ERR-001"\nreason = "Later."', "expires"),
        ('case = "CONF-ERR-001"\nreason = "Later."\nexpires = "2027-06-01"', "expires"),
        ('case = "CONF-ERR-001"\nreason = "Later."\nexpires = 2027-06-01T00:00:00Z', "expires"),
        ('reason = "Later."\nexpires = 2027-06-01', "one of case, operation, table"),
        (
            'case = "CONF-ERR-001"\ntable = "items"\nreason = "Later."\nexpires = 2027-06-01',
            "one of case, operation, table",
        ),
        ('case = ""\nreason = "Later."\nexpires = 2027-06-01', "one of case, operation, table"),
        ('tables = "items"\ntable = "items"\nreason = "L."\nexpires = 2027-06-01', "tables"),
    ],
)
def test_an_entry_that_is_not_complete_and_exact_is_refused(entry: str, expected: str) -> None:
    [problem] = problems_of(f"[[gaps]]\n{entry}\n")

    assert expected in problem


@pytest.mark.req("CTR-R36")
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[[gaps]\n", "TOML"),
        ('gaps = "all"\n', "[[gaps]]"),
        ('gaps = ["items"]\n', "[[gaps]]"),
        ("[[gap]]\n", "gap"),
        (GAPS + GAPS, "twice"),
    ],
)
def test_a_file_that_would_be_read_in_part_is_refused(text: str, expected: str) -> None:
    assert expected in "\n".join(problems_of(text))


@pytest.mark.req("CTR-R36")
def test_every_problem_of_a_file_is_listed() -> None:
    assert len(problems_of('[[gaps]]\ncase = "CONF-ERR-001"\n[[gaps]]\ntable = "items"\n')) == 4


# What a suite written with the conventions of `conformance/` does with the pattern.
SUITE = """\
import { beforeAll, describe, it } from "vitest";
const fail = () => { throw new Error("it ran"); };
describe("a group with every case declared", () => {
  beforeAll(fail);
  it("CONF-ITEMS-001: first", fail);
  it("CONF-ITEMS-001: second", fail);
});
describe("a group that mentions CONF-ITEMS-001", () => {
  it("CONF-ITEMS-002: kept", () => {});
  it("CONF-ITEMS-003: declared too", fail);
  it("CONF-ITEMS-004: unlike CONF-ITEMS-001: kept", () => {});
});
it("a test of the suite itself", () => {});
"""


@pytest.mark.req("CTR-R36")
def test_the_suite_skips_the_declared_cases_and_no_other(
    repository_root: Path, tmp_path: Path
) -> None:
    packages = repository_root / "conformance/node_modules"
    (tmp_path / "node_modules").symlink_to(packages)
    (tmp_path / "planted.test.ts").write_text(SUITE, encoding="utf-8")
    report = tmp_path / "report.json"
    pattern = skipping_pattern(frozenset({"CONF-ITEMS-001", "CONF-ITEMS-003"}))

    run = subprocess.run(  # noqa: S603
        [
            str(packages / ".bin/vitest"),
            "run",
            "--root",
            str(tmp_path),
            "--reporter=json",
            f"--outputFile={report}",
            "--testNamePattern",
            pattern,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert run.returncode == 0, run.stdout + run.stderr
    [file] = json.loads(report.read_text(encoding="utf-8"))["testResults"]
    assert {test["title"] for test in file["assertionResults"] if test["status"] == "passed"} == {
        "CONF-ITEMS-002: kept",
        "CONF-ITEMS-004: unlike CONF-ITEMS-001: kept",
        "a test of the suite itself",
    }
    assert len(file["assertionResults"]) == 6
