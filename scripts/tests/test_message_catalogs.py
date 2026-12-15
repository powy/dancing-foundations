"""The check of the JSON message catalogs sees each fault on its own (ADR-0076)."""

import json
from pathlib import Path

import pytest

from repo_checks.message_catalogs import check, main

PLURAL = [
    {
        "declarations": ["input count", "local countPlural = count: plural"],
        "selectors": ["countPlural"],
        "match": {"countPlural=one": "{count} item", "countPlural=other": "{count} items"},
    }
]
FRENCH_PLURAL = [
    {
        "declarations": ["input count", "local countPlural = count: plural"],
        "selectors": ["countPlural"],
        "match": {"countPlural=one": "{count} élément", "countPlural=other": "{count} éléments"},
    }
]
ENGLISH = {
    "$schema": "https://inlang.com/schema/inlang-message-format",
    "title": "Settings",
    "greeting": "Hello {name}!",
    "items": PLURAL,
    "back": "Back to the {#link}home page{/link}.",
}
FRENCH = {
    "$schema": "https://inlang.com/schema/inlang-message-format",
    "title": "Réglages",
    "greeting": "Bonjour {name} !",
    "items": FRENCH_PLURAL,
    "back": "Retour à la {#link}page d’accueil{/link}.",
}


def write_project(root: Path, french: object = FRENCH, **files: str) -> None:
    messages = root / "frontend" / "messages"
    messages.mkdir(parents=True)
    (root / "frontend" / "project.inlang").mkdir()
    settings = {"baseLocale": "en", "locales": ["en", "fr"]}
    (root / "frontend" / "project.inlang" / "settings.json").write_text(json.dumps(settings))
    (messages / "en.json").write_text(json.dumps(ENGLISH))
    (messages / "fr.json").write_text(json.dumps(french))
    statuses = {"en": "reviewed", "fr": "draft, not reviewed"}
    (messages / "languages.json").write_text(json.dumps(statuses))
    for name, content in files.items():
        (messages / name).write_text(content)


def test_catalogs_that_agree_have_no_problem(tmp_path: Path) -> None:
    write_project(tmp_path)

    assert check(tmp_path) == []


def test_the_committed_catalogs_agree(repository_root: Path) -> None:
    assert check(repository_root) == []


def test_a_missing_translation_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, {key: value for key, value in FRENCH.items() if key != "title"})

    assert check(tmp_path) == ["frontend/messages/fr.json: missing translation of title"]


def test_a_message_that_english_does_not_have_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, {**FRENCH, "orphan": "Orpheline"})

    assert check(tmp_path) == ["frontend/messages/fr.json: orphan is not a message of en.json"]


@pytest.mark.parametrize("empty", ["", "   "])
def test_an_empty_translation_is_named(tmp_path: Path, empty: str) -> None:
    write_project(tmp_path, {**FRENCH, "title": empty})

    assert check(tmp_path) == ["frontend/messages/fr.json: title has an empty translation"]


def test_an_empty_variant_is_named(tmp_path: Path) -> None:
    emptied = [{**FRENCH_PLURAL[0], "match": {"countPlural=one": "", "countPlural=other": "x"}}]
    write_project(tmp_path, {**FRENCH, "items": emptied})

    assert check(tmp_path) == ["frontend/messages/fr.json: items has an empty translation"]


def test_invalid_syntax_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, **{"fr.json": '{"title": "Réglages",}'})

    [problem] = check(tmp_path)
    assert problem.startswith("frontend/messages/fr.json: invalid JSON")


@pytest.mark.parametrize(
    ("key", "text", "found"),
    [
        ("greeting", "Bonjour {nom} !", "['nom']"),
        ("greeting", "Bonjour !", "[]"),
        ("back", "Retour à la page d’accueil.", "[]"),
        ("back", "Retour à la {#lien}page{/lien}.", "['#lien', '/lien']"),
    ],
)
def test_a_parameter_mismatch_is_named(tmp_path: Path, key: str, text: str, found: str) -> None:
    write_project(tmp_path, {**FRENCH, key: text})

    [problem] = check(tmp_path)
    assert problem.startswith(f"frontend/messages/fr.json: {key} has the parameters {found}")


def test_a_variant_that_loses_the_count_is_a_parameter_mismatch(tmp_path: Path) -> None:
    lost = [{**FRENCH_PLURAL[0], "match": {"countPlural=one": "un", "countPlural=other": "des"}}]
    write_project(tmp_path, {**FRENCH, "items": lost})

    [problem] = check(tmp_path)
    assert "items has the parameters []" in problem


def test_a_language_without_a_status_or_a_declaration_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    messages = tmp_path / "frontend" / "messages"
    (messages / "de.json").write_text(json.dumps(FRENCH))

    assert check(tmp_path) == [
        "frontend/project.inlang/settings.json: de has a catalog and is not declared",
        "frontend/messages/languages.json: de has no status",
    ]


def test_a_status_that_is_not_known_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    statuses = {"en": "reviewed", "fr": "probably fine"}
    (tmp_path / "frontend" / "messages" / "languages.json").write_text(json.dumps(statuses))

    [problem] = check(tmp_path)
    assert "the status of fr must be one of reviewed, draft, not reviewed" in problem


def test_the_command_fails_with_the_problems_and_passes_without(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(tmp_path, {**FRENCH, "title": ""})
    monkeypatch.chdir(tmp_path)

    assert main(["check"]) == 1
    assert "fr.json: title has an empty translation" in capsys.readouterr().err

    write_project(tmp_path / "ok")
    monkeypatch.chdir(tmp_path / "ok")
    assert main(["check"]) == 0
