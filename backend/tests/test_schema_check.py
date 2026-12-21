"""The comparison of revisions and the start decision, on plain values (ADR-0080)."""

import pytest

from app.core.schema_check import (
    AheadOfCode,
    AtCodeRevision,
    BehindCode,
    CodeSeries,
    compare_series,
    strictest,
)
from app.core.startup import (
    DatabaseState,
    Refuse,
    Start,
    StartWithWarning,
    decide_start,
)

APPLICATION = CodeSeries("app", frozenset({"a1", "a2"}), head="a2")
AUTHENTICATION = CodeSeries("auth", frozenset({"u1", "u2", "u3"}), head="u3")
BOTH = (APPLICATION, AUTHENTICATION)


def test_a_series_at_its_head_is_at_the_code_revision() -> None:
    assert compare_series((APPLICATION,), frozenset({"a2"})) == (AtCodeRevision("app"),)


def test_a_series_at_an_earlier_revision_is_behind() -> None:
    assert compare_series((APPLICATION,), frozenset({"a1"})) == (BehindCode("app", "a1", "a2"),)


def test_a_series_with_nothing_recorded_is_behind() -> None:
    assert compare_series((APPLICATION,), frozenset()) == (BehindCode("app", None, "a2"),)


def test_a_revision_the_code_does_not_know_is_ahead_and_named() -> None:
    assert compare_series((APPLICATION,), frozenset({"zzz"})) == (
        AheadOfCode("app", frozenset({"zzz"})),
    )


def test_two_series_are_compared_each_on_its_own() -> None:
    results = compare_series(BOTH, frozenset({"a2", "u1"}))

    assert results == (AtCodeRevision("app"), BehindCode("auth", "u1", "u3"))


def test_an_unknown_revision_is_ahead_for_the_series_that_has_no_revision_of_its_own() -> None:
    results = compare_series(BOTH, frozenset({"a2", "u9"}))

    assert results == (AtCodeRevision("app"), AheadOfCode("auth", frozenset({"u9"})))


def test_the_strictest_result_is_behind_even_when_another_series_is_ahead() -> None:
    results = compare_series(BOTH, frozenset({"a9", "u1"}))

    assert strictest(results) == BehindCode("auth", "u1", "u3")


def test_the_strictest_of_ahead_and_current_is_ahead() -> None:
    results = compare_series(BOTH, frozenset({"a2", "u9"}))

    assert strictest(results) == AheadOfCode("auth", frozenset({"u9"}))


def test_nothing_is_strict_when_every_series_is_current() -> None:
    assert strictest(compare_series(BOTH, frozenset({"a2", "u3"}))) is None


def state(revisions: set[str], identity: str | None = "dancing") -> DatabaseState:
    return DatabaseState(revisions=frozenset(revisions), identity=identity)


def test_a_database_at_the_code_revision_starts() -> None:
    assert decide_start(BOTH, state({"a2", "u3"}), "dancing") == Start()


def test_a_database_behind_refuses_and_says_to_migrate() -> None:
    decision = decide_start(BOTH, state({"a2", "u1"}), "dancing")

    assert isinstance(decision, Refuse)
    assert "behind" in decision.reason
    assert "'auth'" in decision.reason
    assert "mise run migrate" in decision.reason


def test_a_database_ahead_starts_with_a_warning_that_names_the_unknown_revision() -> None:
    decision = decide_start(BOTH, state({"a2", "u9"}), "dancing")

    assert isinstance(decision, StartWithWarning)
    assert "u9" in decision.reason


def test_another_projects_database_refuses_even_when_it_looks_ahead() -> None:
    decision = decide_start(BOTH, state({"a2", "u9"}, identity="other"), "dancing")

    assert isinstance(decision, Refuse)
    assert "'other'" in decision.reason


def test_a_database_that_holds_a_name_also_accepted_starts() -> None:
    decision = decide_start(
        BOTH, state({"a2", "u3"}, identity="next"), "current", also_accepted=frozenset({"next"})
    )

    assert decision == Start()


def test_a_name_also_accepted_lets_no_other_project_in() -> None:
    decision = decide_start(
        BOTH, state({"a2", "u3"}, identity="other"), "current", also_accepted=frozenset({"next"})
    )

    assert isinstance(decision, Refuse)
    assert "'other'" in decision.reason


def test_a_database_with_no_identity_refuses() -> None:
    decision = decide_start(BOTH, state({"a2", "u3"}, identity=None), "dancing")

    assert isinstance(decision, Refuse)
    assert "no project identity" in decision.reason


@pytest.mark.parametrize("revisions", [set(), {"a2"}, {"a9"}])
def test_a_series_never_applied_refuses(revisions: set[str]) -> None:
    assert isinstance(decide_start(BOTH, state(revisions), "dancing"), Refuse)
