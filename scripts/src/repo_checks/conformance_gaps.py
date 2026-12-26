"""What a backend declares it does not do yet: `backend-<name>/conformance-gaps.toml` (ADR-0125).

Each gap is one `[[gaps]]` entry: exactly one of `case`, `operation` or `table`, a `reason`, and
`expires`, the first day the gap no longer holds. The document comparison, the schema comparison,
the conformance run and the `CASE-` check each read the file through `declared_gaps`, leave out
what is declared, and fail on a file that is wrong or on a date that is reached (CTR-R36).

The reference backend declares nothing: it is what the others are compared with.
"""

import re
import tomllib
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

type GapKind = Literal["case", "operation", "table"]

GAP_KINDS: tuple[GapKind, ...] = ("case", "operation", "table")
REFERENCE_BACKEND = "fastapi"
BACKEND_FOLDER_PREFIX = "backend-"
ENTRY_KEYS = frozenset({*GAP_KINDS, "reason", "expires"})


@dataclass(frozen=True)
class Gap:
    """One thing of the contract a backend does not do yet."""

    kind: GapKind
    name: str
    reason: str
    expires: date


@dataclass(frozen=True)
class DeclaredGaps:
    """The names a check leaves out, by kind."""

    cases: frozenset[str] = frozenset()
    operations: frozenset[str] = frozenset()
    tables: frozenset[str] = frozenset()


class RefusedGapsError(ValueError):
    """A gap file that cannot be relied on, or a gap whose end date is reached."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = tuple(problems)


def backend_folder(backend: str) -> Path:
    """The folder of a backend beside the reference, relative to the repository."""
    return Path(f"{BACKEND_FOLDER_PREFIX}{backend}")


def gaps_file(backend: str) -> Path:
    """Where a backend declares its gaps, relative to the repository."""
    return backend_folder(backend) / "conformance-gaps.toml"


def parse_gaps(text: str) -> tuple[Gap, ...]:
    """Read the entries of a gap file; refuse the whole file when one of them is not exact."""
    try:
        content = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise RefusedGapsError([f"the file cannot be read as TOML: {error}"]) from error
    entries = content.get("gaps", [])
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise RefusedGapsError(["write each gap as a [[gaps]] table"])
    problems = [f"unknown key: {key}" for key in content if key != "gaps"]
    gaps: list[Gap] = []
    for number, entry in enumerate(entries, start=1):
        parsed = _parsed_entry(entry)
        if isinstance(parsed, Gap):
            gaps.append(parsed)
        else:
            problems += [f"gap {number}: {problem}" for problem in parsed]
    occurrences = Counter((gap.kind, gap.name) for gap in gaps)
    problems += [f"{name}: declared twice" for (_, name), count in occurrences.items() if count > 1]
    if problems:
        raise RefusedGapsError(problems)
    return tuple(gaps)


def _parsed_entry(entry: dict[str, object]) -> Gap | list[str]:
    """Return the gap an entry declares, or everything that is wrong with it."""
    problems = [f"unknown key: {key}" for key in entry if key not in ENTRY_KEYS]
    named = [(kind, _text(entry[kind])) for kind in GAP_KINDS if kind in entry]
    if len(named) != 1 or not named[0][1]:
        problems.append(f"name one of {', '.join(GAP_KINDS)}")
    reason = _text(entry.get("reason"))
    if not reason:
        problems.append("add a reason")
    expires = entry.get("expires")
    # A TOML date and time is read as a `datetime`, which is a `date` too.
    if not isinstance(expires, date) or isinstance(expires, datetime):
        return [*problems, "add expires = YYYY-MM-DD, a date and not a text"]
    if problems:
        return problems
    [(kind, name)] = named
    return Gap(kind=kind, name=name, reason=reason, expires=expires)


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def read_gaps(root: Path, backend: str) -> tuple[Gap, ...]:
    """Read a backend's gap file, whatever the dates in it; no file declares no gap."""
    path = root / gaps_file(backend)
    if not path.is_file():
        return ()
    if backend == REFERENCE_BACKEND:
        raise RefusedGapsError([f"{gaps_file(backend)}: the reference backend declares no gap"])
    try:
        return parse_gaps(path.read_text(encoding="utf-8"))
    except RefusedGapsError as refusal:
        raise RefusedGapsError(
            [f"{gaps_file(backend)}: {problem}" for problem in refusal.problems]
        ) from refusal


def declared_gaps(root: Path, backend: str, today: date) -> DeclaredGaps:
    """Return what a check of this backend leaves out today; refuse a gap past its end date."""
    gaps = read_gaps(root, backend)
    expired = [
        f"{gaps_file(backend)}: {gap.name}: the gap expired on {gap.expires.isoformat()}"
        for gap in gaps
        if gap.expires <= today
    ]
    if expired:
        raise RefusedGapsError(expired)

    def names(kind: GapKind) -> frozenset[str]:
        return frozenset(gap.name for gap in gaps if gap.kind == kind)

    return DeclaredGaps(cases=names("case"), operations=names("operation"), tables=names("table"))


def skipping_pattern(cases: frozenset[str]) -> str:
    """Return the `--testNamePattern` with which Vitest skips the tests of these cases.

    A test's full name is its groups' titles, then its own, which starts with its identifier and a
    colon: the first identifier written so is the test's. Vitest runs no hook of a group whose
    tests are all skipped, so a declared case needs nothing of the backend.
    """
    before_the_identifier = r"(?:(?!CONF-[A-Z]+-\d{3}: ).)*"
    declared = "|".join(re.escape(case) for case in sorted(cases))
    return f"^(?!{before_the_identifier}(?:{declared}): )"
