"""Compares the revisions of the database with those of the code, series by series (ADR-0080).

Pure functions over plain values: nothing here reads a database, a file or the clock. The
caller reads the revisions (`app.core.startup`) and decides what a result means. Each series
of migrations (the application's, later the authentication package's, ADR-0011) is compared on
its own, since one can be ahead while another is behind, and the strictest result applies.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CodeSeries:
    """A series as the code knows it: its label, every revision of it, and its latest."""

    label: str
    revisions: frozenset[str]
    head: str


@dataclass(frozen=True)
class AtCodeRevision:
    series: str


@dataclass(frozen=True)
class BehindCode:
    """The database is at a revision of the series that the code knows, but not the latest."""

    series: str
    database_revision: str | None
    code_head: str


@dataclass(frozen=True)
class AheadOfCode:
    """The database holds revisions that no series of the code knows."""

    series: str
    unknown_revisions: frozenset[str]


SeriesResult = AtCodeRevision | BehindCode | AheadOfCode
# What decides the start: a series that is behind or ahead, or nothing when all are current.
SchemaState = BehindCode | AheadOfCode | None


def compare_series(
    series: tuple[CodeSeries, ...], database_revisions: frozenset[str]
) -> tuple[SeriesResult, ...]:
    """Return one result per series, in the order given.

    `database_revisions` is every revision recorded in the database (one row of
    `alembic_version` per series). A revision that no series knows is attributed to a series
    that has no revision of its own recorded: with two series, one at its head and the other
    at an unknown revision, only the second is ahead.
    """
    known = frozenset().union(*(each.revisions for each in series))
    unknown = database_revisions - known
    # Series with nothing of their own recorded: each can explain one unknown revision. When
    # there are more of them than unknown revisions, one was never applied and which one
    # cannot be told, so all of them are read as behind (the cautious reading).
    unrecorded = sum(1 for each in series if not database_revisions & each.revisions)
    never_applied_possible = unrecorded > len(unknown)
    return tuple(
        _compare_one(each, database_revisions, unknown, never_applied_possible) for each in series
    )


def _compare_one(
    series: CodeSeries,
    database_revisions: frozenset[str],
    unknown: frozenset[str],
    never_applied_possible: bool,
) -> SeriesResult:
    recorded = database_revisions & series.revisions
    if series.head in recorded:
        return AtCodeRevision(series.label)
    if recorded:
        return BehindCode(series.label, min(recorded), series.head)
    if unknown and not never_applied_possible:
        return AheadOfCode(series.label, unknown)
    # Nothing of this series is recorded: it was never applied.
    return BehindCode(series.label, None, series.head)


def strictest(results: tuple[SeriesResult, ...]) -> SchemaState:
    """Return the result that decides the start: behind first, then ahead, then nothing to say.

    A series at the code's revision never decides; `None` means every series is at it.
    """
    behind = [result for result in results if isinstance(result, BehindCode)]
    if behind:
        return behind[0]
    ahead = [result for result in results if isinstance(result, AheadOfCode)]
    if ahead:
        return ahead[0]
    return None
