"""Check the frontend's JSON message catalogs against the English one (ADR-0076).

English is the source: `frontend/messages/en.json`. Every other catalog must have the same
messages, none of them empty, with the same parameters and markup tags, and every language must
be declared in the project's settings and in the language status file. A fault is named with
its file and message, so the fix is the translator's or the agent's to make in one place.
"""

import json
import re
import sys
from pathlib import Path

MESSAGES_FOLDER = Path("frontend/messages")
SETTINGS_FILE = Path("frontend/project.inlang/settings.json")
STATUS_FILE = "languages.json"
SOURCE_LANGUAGE = "en"
STATUSES = ("reviewed", "draft, not reviewed")
# `{name}` is a parameter, `{#link}` and `{/link}` are the two ends of markup.
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")

Catalog = dict[str, object]


def load(path: Path) -> tuple[Catalog, list[str]]:
    """Read a catalog; a file that is not a JSON object is a problem, not an exception."""
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return {}, [f"{MESSAGES_FOLDER}/{path.name}: invalid JSON ({error})"]
    if not isinstance(content, dict):
        return {}, [f"{MESSAGES_FOLDER}/{path.name}: the catalog must be a JSON object"]
    return {key: value for key, value in content.items() if not key.startswith("$")}, []


def texts_of(entry: object) -> list[str] | None:
    """The texts of a message: one string, or the text of each variant; None when malformed."""
    if isinstance(entry, str):
        return [entry]
    if not isinstance(entry, list) or not entry:
        return None
    texts: list[str] = []
    for variant in entry:
        match = variant.get("match") if isinstance(variant, dict) else None
        if not isinstance(match, dict) or not match:
            return None
        if not all(isinstance(text, str) for text in match.values()):
            return None
        texts.extend(match.values())
    return texts


def placeholders_of(texts: list[str]) -> set[str]:
    return {name.strip() for text in texts for name in PLACEHOLDER.findall(text)}


def problems_in_catalog(language: str, catalog: Catalog, source: Catalog) -> list[str]:
    """What is wrong in one catalog, compared with the English one."""
    file = f"{MESSAGES_FOLDER}/{language}.json"
    problems = [
        f"{file}: missing translation of {key}" for key in sorted(source.keys() - catalog.keys())
    ]
    problems += [
        f"{file}: {key} is not a message of {SOURCE_LANGUAGE}.json"
        for key in sorted(catalog.keys() - source.keys())
    ]
    for key in sorted(catalog.keys() & source.keys()):
        texts = texts_of(catalog[key])
        if texts is None:
            problems.append(f"{file}: {key} is not a text or a list of variants")
        elif any(not text.strip() for text in texts):
            problems.append(f"{file}: {key} has an empty translation")
        else:
            expected = placeholders_of(texts_of(source[key]) or [])
            found = placeholders_of(texts)
            if found != expected:
                problems.append(
                    f"{file}: {key} has the parameters {sorted(found)}, "
                    f"{SOURCE_LANGUAGE}.json has {sorted(expected)}"
                )
    return problems


def problems_in_declarations(
    languages: set[str], settings_languages: set[str], statuses: object
) -> list[str]:
    """The languages with a catalog, in the settings and in the status file must be the same."""
    problems = [
        f"{SETTINGS_FILE}: {language} has no catalog"
        for language in sorted(settings_languages - languages)
    ]
    problems += [
        f"{SETTINGS_FILE}: {language} has a catalog and is not declared"
        for language in sorted(languages - settings_languages)
    ]
    if not isinstance(statuses, dict):
        return [
            *problems,
            f"{MESSAGES_FOLDER}/{STATUS_FILE}: must be a JSON object, a status for each language",
        ]
    problems += [
        f"{MESSAGES_FOLDER}/{STATUS_FILE}: {language} has no status"
        for language in sorted(languages - statuses.keys())
    ]
    problems += [
        f"{MESSAGES_FOLDER}/{STATUS_FILE}: {language} has a catalog and no status"
        for language in sorted(statuses.keys() - languages)
    ]
    problems += [
        f"{MESSAGES_FOLDER}/{STATUS_FILE}: the status of {language} must be one of {', '.join(STATUSES)}"
        for language, status in sorted(statuses.items())
        if status not in STATUSES
    ]
    return problems


def check(root: Path) -> list[str]:
    """Every problem of the catalogs under `root`, empty when they agree."""
    folder = root / MESSAGES_FOLDER
    paths = sorted(path for path in folder.glob("*.json") if path.name != STATUS_FILE)
    languages = {path.stem for path in paths}
    if SOURCE_LANGUAGE not in languages:
        return [f"{MESSAGES_FOLDER / (SOURCE_LANGUAGE + '.json')}: the source catalog is missing"]
    problems: list[str] = []
    catalogs: dict[str, Catalog] = {}
    for path in paths:
        catalogs[path.stem], found = load(path)
        problems += found
    if problems:
        return problems
    source = catalogs[SOURCE_LANGUAGE]
    problems += [
        f"{MESSAGES_FOLDER}/{SOURCE_LANGUAGE}.json: {key} is not a text or a list of variants"
        for key in sorted(source)
        if texts_of(source[key]) is None
    ]
    problems += [
        f"{MESSAGES_FOLDER}/{SOURCE_LANGUAGE}.json: {key} is empty"
        for key in sorted(source)
        if any(not text.strip() for text in texts_of(source[key]) or [])
    ]
    for language in sorted(languages - {SOURCE_LANGUAGE}):
        problems += problems_in_catalog(language, catalogs[language], source)
    settings = json.loads((root / SETTINGS_FILE).read_text(encoding="utf-8"))
    statuses = json.loads((folder / STATUS_FILE).read_text(encoding="utf-8"))
    return problems + problems_in_declarations(languages, set(settings["locales"]), statuses)


def main(arguments: list[str]) -> int:
    if arguments != ["check"]:
        sys.stderr.write("usage: python -m repo_checks.message_catalogs check\n")
        return 2
    problems = check(Path.cwd())
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
