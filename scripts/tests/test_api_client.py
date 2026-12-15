"""The freshness check of the generated API client names every kind of difference (ADR-0029)."""

from pathlib import Path

import pytest

from repo_checks import api_client
from repo_checks.api_client import differences, mark_generated_files_unchecked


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


def test_every_generated_file_is_marked_so_tsc_skips_it(tmp_path: Path) -> None:
    write(tmp_path, "sdk.gen.ts", "export const a = 1;\n")
    write(tmp_path, "core/utils.gen.ts", "export const b = 2;\n")

    mark_generated_files_unchecked(tmp_path)

    for name in ("sdk.gen.ts", "core/utils.gen.ts"):
        assert (tmp_path / name).read_text(encoding="utf-8").startswith("// @ts-nocheck\nexport")


def test_check_exits_1_with_the_files_that_differ_and_0_when_fresh(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(api_client, "check_client", lambda root, client: ["changed: sdk.gen.ts"])
    assert api_client.main(["check"]) == 1
    assert "changed: sdk.gen.ts" in capsys.readouterr().err

    monkeypatch.setattr(api_client, "check_client", lambda root, client: [])
    assert api_client.main(["check"]) == 0


def test_an_unknown_command_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert api_client.main(["publish"]) == 2
    assert "usage" in capsys.readouterr().err
