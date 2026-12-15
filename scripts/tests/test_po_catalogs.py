"""The check of the email `.po` catalogs sees each fault on its own (ADR-0076)."""

import json
from pathlib import Path

import pytest

from repo_checks.po_catalogs import check, main, parse

FOLDER = "contract/emails"
HEADER = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
TEMPLATE = (
    HEADER
    + 'msgid "Hello %(name)s."\nmsgstr ""\n\n'
    + 'msgid "Bye."\nmsgstr ""\n\n'
    + 'msgid "One item"\nmsgid_plural "%(count)d items"\nmsgstr[0] ""\nmsgstr[1] ""\n'
)
ENGLISH = (
    HEADER
    + 'msgid "Hello %(name)s."\nmsgstr "Hello %(name)s."\n\n'
    + 'msgid "Bye."\nmsgstr "Bye."\n\n'
    + 'msgid "One item"\nmsgid_plural "%(count)d items"\n'
    + 'msgstr[0] "One item"\nmsgstr[1] "%(count)d items"\n'
)
FRENCH = (
    HEADER
    + 'msgid "Hello %(name)s."\nmsgstr "Bonjour %(name)s."\n\n'
    + 'msgid "Bye."\nmsgstr "Au "\n"revoir."\n\n'
    + 'msgid "One item"\nmsgid_plural "%(count)d items"\n'
    + 'msgstr[0] "Un élément"\nmsgstr[1] "%(count)d éléments"\n'
)
DESCRIPTION = (
    "# greeting\n\nLink: none\n\n"
    '- "Hello %(name)s." | values: name\n'
    '- "Bye." | values: none\n'
    '- "One item" | values: count\n'
)


def write_project(root: Path, french: str = FRENCH, template: str = TEMPLATE) -> None:
    folder = root / FOLDER
    for language, content in {"en": ENGLISH, "fr": french}.items():
        (folder / language / "LC_MESSAGES").mkdir(parents=True)
        (folder / language / "LC_MESSAGES" / "messages.po").write_text(content, encoding="utf-8")
    (folder / "messages.pot").write_text(template, encoding="utf-8")
    (folder / "greeting.md").write_text(DESCRIPTION, encoding="utf-8")
    statuses = {"en": "reviewed", "fr": "draft, not reviewed"}
    (folder / "languages.json").write_text(json.dumps(statuses))
    (root / "frontend" / "project.inlang").mkdir(parents=True)
    settings = {"baseLocale": "en", "locales": ["en", "fr"]}
    (root / "frontend" / "project.inlang" / "settings.json").write_text(json.dumps(settings))


def french_without(text: str) -> str:
    return FRENCH.replace(text, "")


def test_catalogs_that_agree_have_no_problem(tmp_path: Path) -> None:
    write_project(tmp_path)

    assert check(tmp_path) == []


def test_the_committed_catalogs_agree(repository_root: Path) -> None:
    assert check(repository_root) == []


def test_a_string_split_over_lines_is_joined() -> None:
    entries = parse(FRENCH)

    assert [entry.translations for entry in entries][2] == ("Au revoir.",)


def test_a_missing_translation_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, french_without('msgid "Bye."\nmsgstr "Au "\n"revoir."\n\n'))

    assert check(tmp_path) == [
        f'{FOLDER}/fr/LC_MESSAGES/messages.po: missing translation of "Bye."'
    ]


def test_a_stale_translation_is_named(tmp_path: Path) -> None:
    stale = FRENCH + '\nmsgid "Old text."\nmsgstr "Ancien texte."\n'
    write_project(tmp_path, stale)

    [problem] = check(tmp_path)
    assert problem.startswith(
        f'{FOLDER}/fr/LC_MESSAGES/messages.po: "Old text." is not in messages.pot'
    )


def test_a_reworded_source_makes_the_old_translation_stale_and_the_new_text_missing(
    tmp_path: Path,
) -> None:
    write_project(tmp_path, template=TEMPLATE.replace('"Bye."', '"Goodbye."'))

    problems = check(tmp_path)

    assert len(problems) == 6  # two catalogs, plus the description that still names "Bye."
    assert any('missing translation of "Goodbye."' in problem for problem in problems)
    assert any('"Bye." is not in messages.pot' in problem for problem in problems)


@pytest.mark.parametrize("empty", ['""', '"  "'])
def test_an_empty_translation_is_named(tmp_path: Path, empty: str) -> None:
    write_project(tmp_path, FRENCH.replace('msgstr "Bonjour %(name)s."', f"msgstr {empty}"))

    [problem] = check(tmp_path)
    assert problem.endswith('"Hello %(name)s." has an empty translation')


def test_an_empty_plural_form_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, FRENCH.replace('msgstr[0] "Un élément"', 'msgstr[0] ""'))

    [problem] = check(tmp_path)
    assert problem.endswith('"One item" has an empty translation')


def test_a_fuzzy_translation_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, FRENCH.replace('msgid "Bye."', '#, fuzzy\nmsgid "Bye."'))

    [problem] = check(tmp_path)
    assert problem.endswith('"Bye." is marked fuzzy')


def test_a_fuzzy_flag_right_after_the_previous_entry_is_still_seen(tmp_path: Path) -> None:
    write_project(tmp_path, FRENCH.replace('\n\nmsgid "Bye."', '\n#, fuzzy\nmsgid "Bye."'))

    [problem] = check(tmp_path)
    assert problem.endswith('"Bye." is marked fuzzy')


@pytest.mark.parametrize(
    ("text", "found"),
    [("Bonjour %(nom)s.", "['nom']"), ("Bonjour.", "[]")],
)
def test_a_parameter_mismatch_is_named(tmp_path: Path, text: str, found: str) -> None:
    write_project(tmp_path, FRENCH.replace("Bonjour %(name)s.", text))

    [problem] = check(tmp_path)
    assert f'"Hello %(name)s." has the parameters {found}' in problem


def test_a_missing_plural_form_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, FRENCH.replace('msgstr[1] "%(count)d éléments"\n', ""))

    problems = check(tmp_path)

    assert any(problem.endswith('"One item" needs its plural forms') for problem in problems)


def test_a_line_that_is_not_po_is_named(tmp_path: Path) -> None:
    write_project(tmp_path, FRENCH + "\nthis is not a catalog line\n")

    [problem] = check(tmp_path)
    assert problem.startswith(f"{FOLDER}/fr/LC_MESSAGES/messages.po: line ")


def test_a_language_the_frontend_does_not_declare_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    settings = tmp_path / "frontend" / "project.inlang" / "settings.json"
    settings.write_text(json.dumps({"locales": ["en"]}))

    [problem] = check(tmp_path)
    assert "fr has a catalog and is not declared" in problem


def test_a_language_without_a_status_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    (tmp_path / FOLDER / "languages.json").write_text(json.dumps({"en": "reviewed"}))

    assert check(tmp_path) == [f"{FOLDER}/languages.json: fr has no status"]


def test_a_missing_template_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    (tmp_path / FOLDER / "messages.pot").unlink()

    assert check(tmp_path) == [f"{FOLDER}/messages.pot: the template is missing"]


def test_main_reports_a_fault_with_a_failing_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_project(tmp_path, french_without('msgid "Bye."\nmsgstr "Au "\n"revoir."\n\n'))
    monkeypatch.chdir(tmp_path)

    assert main(["check"]) == 1
    assert 'missing translation of "Bye."' in capsys.readouterr().err


def test_main_refuses_other_arguments() -> None:
    assert main([]) == 2


def with_description(root: Path, content: str) -> None:
    (root / FOLDER / "greeting.md").write_text(content, encoding="utf-8")


@pytest.mark.req("CTR-R23")
def test_a_template_text_in_no_description_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    with_description(tmp_path, DESCRIPTION.replace('- "Bye." | values: none\n', ""))

    assert check(tmp_path) == [f'{FOLDER}: "Bye." is in messages.pot and in no email description']


@pytest.mark.req("CTR-R23")
def test_a_described_text_not_in_the_template_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    with_description(tmp_path, DESCRIPTION + '- "Gone." | values: none\n')

    assert check(tmp_path) == [f'{FOLDER}/greeting.md: "Gone." is not in messages.pot']


@pytest.mark.req("CTR-R23")
def test_named_values_that_differ_from_the_text_are_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    with_description(tmp_path, DESCRIPTION.replace("values: name", "values: first_name"))

    [problem] = check(tmp_path)
    assert "lists the values ['first_name'], the text has ['name']" in problem


@pytest.mark.req("CTR-R23")
def test_a_description_without_a_link_line_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    with_description(tmp_path, DESCRIPTION.replace("Link: none\n", ""))

    [problem] = check(tmp_path)
    assert problem.startswith(f"{FOLDER}/greeting.md: no `Link:` line")


@pytest.mark.req("CTR-R23")
def test_a_description_with_no_message_is_named(tmp_path: Path) -> None:
    write_project(tmp_path)
    (tmp_path / FOLDER / "empty.md").write_text("Link: none\n", encoding="utf-8")

    assert check(tmp_path) == [f"{FOLDER}/empty.md: describes no message"]


@pytest.mark.req("CTR-R23")
def test_the_readme_of_the_folder_is_not_a_description(tmp_path: Path) -> None:
    write_project(tmp_path)
    (tmp_path / FOLDER / "README.md").write_text("# Emails\n", encoding="utf-8")

    assert check(tmp_path) == []
