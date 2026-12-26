"""`docs/backends.md` says what each backend does not do yet, from the gap files (CTR-R36)."""

import shutil
import tomllib
from datetime import date
from pathlib import Path

import pytest

from repo_checks.backend_parity import PAGE, check, main, parity_section
from repo_checks.conformance_gaps import Gap

UNTIL = date(2027, 6, 1)


@pytest.fixture
def checkout(repository_root: Path, tmp_path: Path) -> Path:
    """A repository with the contract, the page, and one backend beside the reference."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "contract").mkdir()
    (tmp_path / "backend-nest").mkdir()
    for path in (
        PAGE,
        Path("contract/openapi.json"),
        Path("contract/openapi-operator.json"),
        Path("contract/schema.sql"),
        Path("contract/behavior-cases.md"),
    ):
        shutil.copyfile(repository_root / path, tmp_path / path)
    return tmp_path


def declare(checkout: Path, *entries: str) -> None:
    text = "".join(
        f'[[gaps]]\n{entry}\nreason = "Not built yet."\nexpires = {UNTIL}\n' for entry in entries
    )
    (checkout / "backend-nest/conformance-gaps.toml").write_text(text, encoding="utf-8")


@pytest.mark.req("CTR-R36")
def test_the_committed_page_is_fresh(repository_root: Path) -> None:
    assert check(repository_root) == []


@pytest.mark.req("CTR-R36")
def test_a_gap_declared_without_generating_the_page_again_fails(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(checkout)
    assert main(["generate"]) == 0
    assert main(["check"]) == 0
    before = (checkout / PAGE).read_text(encoding="utf-8")

    declare(checkout, 'operation = "items_list"')

    assert main(["check"]) == 1
    assert "mise run generate:parity" in capsys.readouterr().err
    assert main(["generate"]) == 0
    assert main(["check"]) == 0
    page = (checkout / PAGE).read_text(encoding="utf-8")
    assert "| `items_list` | operation | Not built yet. | 2027-06-01 |" in page.splitlines()
    # What a person wrote on the page stays.
    assert before.split("<!--")[0] == page.split("<!--")[0]
    assert before.split("-->")[-1] == page.split("-->")[-1]


@pytest.mark.req("CTR-R36")
def test_the_section_counts_the_gaps_of_each_backend_and_names_the_first_date() -> None:
    first = Gap("table", "items", "Later.", date(2027, 4, 1))
    second = Gap("operation", "items_list", "Later.", UNTIL)
    third = Gap("operation", "items_get", "Later.", UNTIL)

    lines = parity_section({"nest": (second, first, third), "rust": ()}).splitlines()

    assert "| `nest` | 2 | 0 | 1 | 2027-04-01 |" in lines
    assert "| `rust` | 0 | 0 | 0 | none |" in lines
    assert "### `nest`" in lines
    assert "### `rust`" not in lines


@pytest.mark.req("CTR-R36")
def test_a_reason_cannot_break_the_table() -> None:
    gap = Gap("table", "items", "Waits for `a | b`\nand <!-- more", UNTIL)

    section = parity_section({"nest": (gap,)})

    assert (
        "| `items` | table | Waits for `a \\| b` and &lt;!-- more | 2027-06-01 |"
        in section.splitlines()
    )


@pytest.mark.req("CTR-R36")
@pytest.mark.parametrize(
    "entry",
    ['operation = "items_lst"', 'case = "CONF-ITEMS-999"', 'table = "item"'],
)
def test_a_gap_that_names_nothing_of_the_contract_is_refused(checkout: Path, entry: str) -> None:
    declare(checkout, entry)

    [problem] = check(checkout)

    assert "backend-nest/conformance-gaps.toml" in problem
    assert entry.split('"')[1] in problem


@pytest.mark.req("CTR-R36")
def test_the_page_is_not_written_from_a_file_that_is_refused(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(checkout)
    before = (checkout / PAGE).read_text(encoding="utf-8")
    (checkout / "backend-nest/conformance-gaps.toml").write_text("[[gaps]]\n", encoding="utf-8")

    assert main(["generate"]) == 1

    assert "backend-nest/conformance-gaps.toml" in capsys.readouterr().err
    assert (checkout / PAGE).read_text(encoding="utf-8") == before


@pytest.mark.req("CTR-R36")
def test_a_page_without_its_markers_is_refused(checkout: Path) -> None:
    (checkout / PAGE).write_text("# Backends\n", encoding="utf-8")

    [problem] = check(checkout)

    assert "marker" in problem


@pytest.mark.req("CTR-R36")
def test_an_expired_gap_does_not_fail_the_page(
    checkout: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The four readers refuse it; the reference's pull requests never wait for it (ADR-0125).
    monkeypatch.chdir(checkout)
    (checkout / "backend-nest/conformance-gaps.toml").write_text(
        '[[gaps]]\noperation = "items_list"\nreason = "Not built yet."\nexpires = 2020-01-01\n',
        encoding="utf-8",
    )

    assert main(["generate"]) == 0
    assert main(["check"]) == 0
    page = (checkout / PAGE).read_text(encoding="utf-8")
    assert "| `items_list` | operation | Not built yet. | 2020-01-01 |" in page.splitlines()


@pytest.mark.req("CTR-R36")
def test_lint_checks_the_page_and_the_named_task_generates_it(repository_root: Path) -> None:
    tasks = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tasks"]

    assert any("repo_checks.backend_parity check" in command for command in tasks["lint"]["run"])
    assert "repo_checks.backend_parity generate" in tasks["generate:parity"]["run"]
