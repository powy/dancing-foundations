"""The clock and the identifier helpers (ADR-0063, ADR-0084)."""

from datetime import UTC, timedelta

from app.core.clock import utc_now
from app.core.identifiers import new_identifier, new_random_identifier


def test_utc_now_is_an_aware_utc_instant() -> None:
    now = utc_now()

    assert now.tzinfo is UTC
    assert now.utcoffset() == timedelta(0)


def test_an_identifier_is_version_7() -> None:
    assert new_identifier().version == 7


def test_identifiers_made_one_after_the_other_are_distinct() -> None:
    assert new_identifier() != new_identifier()


def test_a_random_identifier_is_version_4() -> None:
    assert new_random_identifier().version == 4
