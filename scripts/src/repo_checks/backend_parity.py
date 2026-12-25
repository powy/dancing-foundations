"""The parity table of `docs/backends.md`, written from the gap files (ADR-0125, rule 4; CTR-R36).

`generate` writes the part of the page between its two markers: what each backend does not do yet,
from its `conformance-gaps.toml`. `check`, which `mise run lint` runs, fails when that part is
stale, when a gap file is wrong, or when a gap names nothing of the contract.

Neither fails on a gap past its end date: that would stop every pull request, the reference's
too, which never waits for another backend. The checks of the backend itself fail (`declared_gaps`).
"""

import json
import re
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from repo_checks import behavior_cases, contract
from repo_checks.conformance_gaps import (
    GAP_KINDS,
    Gap,
    GapKind,
    RefusedGapsError,
    gaps_file,
    read_gaps,
)
from repo_checks.schema_snapshot import SNAPSHOT
from repo_checks.schema_tables import CREATED_TABLE

PAGE = Path("docs/backends.md")
START_MARKER = "<!-- The parity table, written by `mise run generate:parity`: do not edit. -->"
END_MARKER = "<!-- End of the parity table. -->"
BACKEND_FOLDER_PREFIX = "backend-"


def names_of_the_contract(root: Path) -> Mapping[GapKind, frozenset[str]]:
    """Return what a gap may name: the listed cases, the documents' operations, the tables."""
    cases = (root / behavior_cases.CASES_FILE).read_text(encoding="utf-8")
    documents = [
        json.loads((root / document.path).read_text(encoding="utf-8"))
        for document in contract.DOCUMENTS
    ]
    schema = (root / SNAPSHOT).read_text(encoding="utf-8")
    return {
        "case": frozenset(entry.identifier for entry in behavior_cases.entries(cases)),
        "operation": frozenset(
            operation["operationId"]
            for document in documents
            for path_item in document["paths"].values()
            for operation in path_item.values()
            if "operationId" in operation
        ),
        "table": frozenset(re.findall(CREATED_TABLE, schema)),
    }


def gaps_of_every_backend(root: Path) -> dict[str, tuple[Gap, ...]]:
    """Read the gap file of each backend beside the reference; refuse a gap that names nothing."""
    backends = sorted(
        folder.name.removeprefix(BACKEND_FOLDER_PREFIX)
        for folder in root.glob(f"{BACKEND_FOLDER_PREFIX}*")
        if folder.is_dir()
    )
    gaps_of = {backend: read_gaps(root, backend) for backend in backends}
    known_names = names_of_the_contract(root)
    unknown = [
        f"{gaps_file(backend)}: {gap.name}: no {gap.kind} of the contract has this name"
        for backend, gaps in gaps_of.items()
        for gap in gaps
        if gap.name not in known_names[gap.kind]
    ]
    if unknown:
        raise RefusedGapsError(unknown)
    return gaps_of


def parity_section(gaps_of: Mapping[str, tuple[Gap, ...]]) -> str:
    """Return the generated part of the page: a line per backend, then each one's gaps."""
    summary = [
        "| Backend | Operations not built | Cases not kept | Tables missing | First end date |",
        "| --- | --- | --- | --- | --- |",
        "| `fastapi`, the reference | 0 | 0 | 0 | none |",
        *(_summary_line(backend, gaps) for backend, gaps in gaps_of.items()),
    ]
    details = [_details(backend, gaps) for backend, gaps in gaps_of.items() if gaps]
    return "\n\n".join(["\n".join(summary), *details])


def _summary_line(backend: str, gaps: tuple[Gap, ...]) -> str:
    count = Counter(gap.kind for gap in gaps)
    first_date = min((gap.expires for gap in gaps), default=None)
    return (
        f"| `{backend}` | {count['operation']} | {count['case']} | {count['table']}"
        f" | {first_date or 'none'} |"
    )


def _details(backend: str, gaps: tuple[Gap, ...]) -> str:
    # In the order of `GAP_KINDS`, then as the file has them.
    ordered = sorted(gaps, key=lambda gap: GAP_KINDS.index(gap.kind))
    lines = [
        f"| `{gap.name}` | {gap.kind} | {_cell(gap.reason)} | {gap.expires} |" for gap in ordered
    ]
    return "\n".join(
        [f"### `{backend}`", "", "| Missing | Kind | Reason | Until |", "| --- | --- | --- | --- |"]
        + lines
    )


def _cell(text: str) -> str:
    """Return a text as one cell: on one line, with nothing that ends the cell or opens a tag."""
    return " ".join(text.split()).replace("|", "\\|").replace("<", "&lt;")


def with_section(page: str, section: str) -> str | None:
    """Return the page with its generated part replaced; nothing when its two markers are not there."""
    before, start, rest = page.partition(START_MARKER)
    _, end, after = rest.partition(END_MARKER)
    if not start or not end:
        return None
    return f"{before}{start}\n\n{section}\n\n{end}{after}"


def fresh_page(root: Path) -> str:
    """Return the page as the gap files make it; refuse a wrong file or a page without markers."""
    path = root / PAGE
    section = parity_section(gaps_of_every_backend(root))
    page = with_section(path.read_text(encoding="utf-8"), section) if path.is_file() else None
    if page is None:
        raise RefusedGapsError([f"{PAGE}: missing, or without the two markers of the parity table"])
    return page


def check(root: Path) -> list[str]:
    """Name what is wrong with the gap files or the page; empty when the page is fresh."""
    try:
        page = fresh_page(root)
    except RefusedGapsError as refusal:
        return list(refusal.problems)
    if (root / PAGE).read_text(encoding="utf-8") != page:
        return [f"changed: {PAGE}: run `mise run generate:parity`"]
    return []


def main(arguments: list[str]) -> int:
    root = Path.cwd()
    if arguments == ["generate"]:
        try:
            page = fresh_page(root)
        except RefusedGapsError as refusal:
            sys.stderr.write(f"{refusal}\n")
            return 1
        (root / PAGE).write_text(page, encoding="utf-8")
        return 0
    if arguments == ["check"]:
        problems = check(root)
        for problem in problems:
            sys.stderr.write(f"{problem}\n")
        return 1 if problems else 0
    sys.stderr.write("usage: python -m repo_checks.backend_parity generate|check\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
