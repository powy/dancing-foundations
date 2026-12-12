"""The freshness check of the generated API client names every kind of difference (ADR-0029)."""

from pathlib import Path

from repo_checks.api_client import differences


def write(folder: Path, name: str, content: str) -> None:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_identical_folders_have_no_difference(tmp_path: Path) -> None:
    for folder in (tmp_path / "committed", tmp_path / "fresh"):
        write(folder, "sdk.gen.ts", "same")
        write(folder, "core/utils.gen.ts", "same")

    assert differences(tmp_path / "committed", tmp_path / "fresh") == []


def test_a_changed_a_missing_and_an_unexpected_file_are_each_named(tmp_path: Path) -> None:
    committed, fresh = tmp_path / "committed", tmp_path / "fresh"
    write(committed, "sdk.gen.ts", "old")
    write(committed, "removed.gen.ts", "gone from the schema")
    write(fresh, "sdk.gen.ts", "new")
    write(fresh, "types.gen.ts", "added by the schema")

    assert differences(committed, fresh) == [
        "missing: types.gen.ts",
        "unexpected: removed.gen.ts",
        "changed: sdk.gen.ts",
    ]


def test_a_client_that_was_never_committed_is_all_missing(tmp_path: Path) -> None:
    fresh = tmp_path / "fresh"
    write(fresh, "sdk.gen.ts", "new")

    assert differences(tmp_path / "absent", fresh) == ["missing: sdk.gen.ts"]
