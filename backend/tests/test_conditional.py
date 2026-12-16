"""The reading of `If-Match` (ADR-0067) and the schema of a settings change (ADR-0062)."""

import pytest

from app.core.conditional import IfMatchVersions, NoIfMatch, etag_of, parse_if_match
from app.platform.accounts.account_settings import AccountSettingsChange, merge_document


@pytest.mark.req("CASE-CONC-002")
@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ('"3"', {3}),
        ('W/"3"', {3}),
        ('"2", "3"', {2, 3}),
        ("*", set()),
        ("3", set()),
        ('"x"', set()),
        ('"-1"', set()),
        ('""', set()),
        ('"' + "9" * 5000 + '"', set()),
        ('"٣"', set()),
    ],
)
def test_if_match_names_the_versions_it_holds_and_never_fails(
    header: str, expected: set[int]
) -> None:
    assert parse_if_match(header) == IfMatchVersions(frozenset(expected))


def test_a_missing_or_blank_if_match_is_no_if_match() -> None:
    assert parse_if_match(None) == NoIfMatch()
    assert parse_if_match("  ") == NoIfMatch()


def test_the_tag_of_a_version_is_the_quoted_number() -> None:
    assert etag_of(7) == '"7"'


@pytest.mark.req("CASE-CONC-003")
def test_the_published_schema_of_a_change_promises_no_value_for_a_setting_left_out() -> None:
    properties = AccountSettingsChange.model_json_schema()["properties"]

    assert all("default" not in schema for schema in properties.values())


@pytest.mark.req("CASE-CONC-001")
def test_a_merge_replaces_removes_and_merges_nested_objects_without_touching_its_inputs() -> None:
    stored = {"a": 1, "b": {"x": 1, "y": 2}, "c": 3}
    change = {"a": None, "b": {"y": None, "z": 9}, "d": [1]}

    merged = merge_document(stored, change)

    assert merged == {"b": {"x": 1, "z": 9}, "c": 3, "d": [1]}
    assert stored == {"a": 1, "b": {"x": 1, "y": 2}, "c": 3}
    assert change == {"a": None, "b": {"y": None, "z": 9}, "d": [1]}
