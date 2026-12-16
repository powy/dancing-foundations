"""Check the gettext catalogs of the emails, and the description of each email (ADR-0076, CTR-R23).

The catalogs live in `contract/emails/`, read by every backend. Beside them, one `<email>.md`
describes each email: its message identifiers (the source texts), the named values of each, and
the exact form of its link. The description and the template must agree: every text of the
template is described, every described text is in the template, and the named values listed are
the parameters of the text.

The template `messages.pot` lists the source texts. Every language has a `.po` catalog that must
translate exactly those texts: none missing, none left over from a text that was removed or
reworded, none empty or marked `fuzzy`, with the same `%(name)s` parameters as the source and the
same number of plural forms. Every language must also be one of the enabled languages the frontend
declares and have a status in `languages.json`. A fault is named with its file and text.
"""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

LOCALE_FOLDER = Path("contract/emails")
README = "README.md"
TEMPLATE = "messages.pot"
STATUS_FILE = "languages.json"
CATALOG = Path("LC_MESSAGES/messages.po")
SETTINGS_FILE = Path("frontend/project.inlang/settings.json")
STATUSES = ("reviewed", "draft, not reviewed")
# `%(name)s`, `%(count)d`: the parameters of a Python format; `%%` is a literal percent sign.
PARAMETER = re.compile(r"%\((\w+)\)[sdif]")
KEYWORD = re.compile(r"^(msgctxt|msgid_plural|msgid|msgstr(?:\[(\d+)\])?)\s+(.*)$")
# A described message: `- "<source text>" | values: name, name` (`values: none` when it has none).
MESSAGE_LINE = re.compile(r'^- "(.+)" \| values: (.+)$')
LINK_LINE = re.compile(r"^Link: (\S.*)$")
ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


@dataclass(frozen=True)
class Entry:
    """One message of a catalog: its source text, its plural source and its translations."""

    msgid: str
    plural: str | None
    translations: tuple[str, ...]
    fuzzy: bool


def unquote(text: str) -> str:
    """The text inside one quoted `.po` string; raises ValueError when it is not one."""
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        raise ValueError("a string must be in double quotes")
    body = text[1:-1]
    return re.sub(r"\\(.)", lambda found: ESCAPES.get(found.group(1), found.group(0)), body)


def tokens(content: str) -> list[tuple[str, str]]:
    """The keywords of a `.po` file with their text, strings continued on later lines joined.

    A key is `fuzzy` (the flag), `msgctxt`, `msgid`, `msgid_plural` or `msgstr[<n>]`.
    """
    found: list[tuple[str, str]] = []
    for number, raw in enumerate(content.splitlines(), start=1):
        line = raw.strip()
        if line.startswith("#,"):
            if "fuzzy" in (flag.strip() for flag in line[2:].split(",")):
                found.append(("fuzzy", ""))
        elif line.startswith('"'):
            if not found or found[-1][0] == "fuzzy":
                raise ValueError(f"line {number}: a string with no keyword before it")
            key, text = found[-1]
            found[-1] = (key, text + unquote(line))
        elif line and not line.startswith("#"):
            match = KEYWORD.match(line)
            if match is None:
                raise ValueError(f"line {number}: not a .po line")
            key = "msgstr[0]" if match.group(1) == "msgstr" else match.group(1)
            found.append((key, unquote(match.group(3))))
    return found


def parse(content: str) -> list[Entry]:
    """The entries of a `.po` or `.pot` file, header included; raises ValueError on a bad line."""
    entries: list[Entry] = []
    fuzzy = False
    msgid = ""
    plural: str | None = None
    forms: dict[int, str] = {}
    started, started_fuzzy = False, False
    for key, text in [*tokens(content), ("msgid", "")]:
        if key == "fuzzy":
            fuzzy = True
        elif key == "msgid":
            if started:
                ordered = tuple(forms[index] for index in sorted(forms))
                entries.append(Entry(msgid, plural, ordered, started_fuzzy))
            started, started_fuzzy = True, fuzzy
            msgid, plural, forms, fuzzy = text, None, {}, False
        elif key == "msgid_plural":
            plural = text
        elif key.startswith("msgstr["):
            forms[int(key[7:-1])] = text
    return entries


def parameters_of(text: str) -> set[str]:
    return set(PARAMETER.findall(text))


def messages_of(entries: list[Entry]) -> dict[str, Entry]:
    """The entries by source text, without the header (the entry whose source text is empty)."""
    return {entry.msgid: entry for entry in entries if entry.msgid}


def problems_in_catalog(
    language: str, catalog: dict[str, Entry], template: dict[str, Entry]
) -> list[str]:
    """What is wrong in one language's catalog, compared with the template."""
    file = f"{LOCALE_FOLDER}/{language}/{CATALOG}"
    problems = [
        f'{file}: missing translation of "{text}"'
        for text in sorted(template.keys() - catalog.keys())
    ]
    problems += [
        f'{file}: "{text}" is not in {TEMPLATE} (stale: removed or reworded in the source)'
        for text in sorted(catalog.keys() - template.keys())
    ]
    for text in sorted(catalog.keys() & template.keys()):
        entry, source = catalog[text], template[text]
        if entry.fuzzy:
            problems.append(f'{file}: "{text}" is marked fuzzy')
        elif not entry.translations or any(not form.strip() for form in entry.translations):
            problems.append(f'{file}: "{text}" has an empty translation')
        else:
            expected = parameters_of(source.msgid) | parameters_of(source.plural or "")
            found = set().union(*(parameters_of(form) for form in entry.translations))
            if found != expected:
                problems.append(
                    f'{file}: "{text}" has the parameters {sorted(found)}, '
                    f"the source has {sorted(expected)}"
                )
            if source.plural is not None and len(entry.translations) < 2:
                problems.append(f'{file}: "{text}" needs its plural forms')
    return problems


def problems_in_declarations(
    languages: set[str], settings_languages: set[str], statuses: object
) -> list[str]:
    """The languages with a catalog, in the frontend's settings and in the status file agree."""
    problems = [
        f"{SETTINGS_FILE}: {language} has no email catalog"
        for language in sorted(settings_languages - languages)
    ]
    problems += [
        f"{LOCALE_FOLDER}: {language} has a catalog and is not declared in {SETTINGS_FILE}"
        for language in sorted(languages - settings_languages)
    ]
    if not isinstance(statuses, dict):
        return [*problems, f"{LOCALE_FOLDER}/{STATUS_FILE}: must be a JSON object"]
    problems += [
        f"{LOCALE_FOLDER}/{STATUS_FILE}: {language} has no status"
        for language in sorted(languages - statuses.keys())
    ]
    problems += [
        f"{LOCALE_FOLDER}/{STATUS_FILE}: {language} has a status and no catalog"
        for language in sorted(statuses.keys() - languages)
    ]
    problems += [
        f"{LOCALE_FOLDER}/{STATUS_FILE}: the status of {language} must be one of {', '.join(STATUSES)}"
        for language, status in sorted(statuses.items())
        if status not in STATUSES
    ]
    return problems


def problems_in_description(
    name: str, content: str, template: dict[str, Entry]
) -> tuple[list[str], set[str]]:
    """What is wrong in one email's description, and the source texts it describes."""
    file = f"{LOCALE_FOLDER}/{name}"
    lines = content.splitlines()
    problems: list[str] = []
    described: set[str] = set()
    if not any(LINK_LINE.match(line) for line in lines):
        problems.append(f"{file}: no `Link:` line (write `Link: none` when the email has no link)")
    for line in lines:
        match = MESSAGE_LINE.match(line)
        if match is None:
            continue
        text, listed = match.group(1), match.group(2)
        if text not in template:
            problems.append(f'{file}: "{text}" is not in {TEMPLATE}')
            continue
        described.add(text)
        values = set() if listed.strip() == "none" else {v.strip() for v in listed.split(",")}
        source = template[text]
        expected = parameters_of(source.msgid) | parameters_of(source.plural or "")
        if values != expected:
            problems.append(
                f'{file}: "{text}" lists the values {sorted(values)}, '
                f"the text has {sorted(expected)}"
            )
    if not described:
        problems.append(f"{file}: describes no message")
    return problems, described


def problems_in_descriptions(folder: Path, template: dict[str, Entry]) -> list[str]:
    """Every email has a description, and every text of the template is in one."""
    files = sorted(path for path in folder.glob("*.md") if path.name != README)
    problems: list[str] = []
    described: set[str] = set()
    for path in files:
        found, texts = problems_in_description(
            path.name, path.read_text(encoding="utf-8"), template
        )
        problems += found
        described |= texts
    problems += [
        f'{LOCALE_FOLDER}: "{text}" is in {TEMPLATE} and in no email description'
        for text in sorted(template.keys() - described)
    ]
    return problems


def load(path: Path, display: str) -> tuple[dict[str, Entry], list[str]]:
    """Read one catalog; a file that cannot be parsed is a problem, not an exception."""
    try:
        return messages_of(parse(path.read_text(encoding="utf-8"))), []
    except (ValueError, OSError) as error:
        return {}, [f"{display}: {error}"]


def check(root: Path) -> list[str]:
    """Every problem of the email catalogs under `root`, empty when they agree."""
    folder = root / LOCALE_FOLDER
    template_path = folder / TEMPLATE
    if not template_path.is_file():
        return [f"{LOCALE_FOLDER / TEMPLATE}: the template is missing"]
    template, problems = load(template_path, f"{LOCALE_FOLDER / TEMPLATE}")
    languages = {path.parent.parent.name for path in folder.glob(f"*/{CATALOG}")}
    catalogs: dict[str, dict[str, Entry]] = {}
    for language in sorted(languages):
        catalogs[language], found = load(
            folder / language / CATALOG, f"{LOCALE_FOLDER}/{language}/{CATALOG}"
        )
        problems += found
    if problems:
        return problems
    for language, catalog in catalogs.items():
        problems += problems_in_catalog(language, catalog, template)
    settings = json.loads((root / SETTINGS_FILE).read_text(encoding="utf-8"))
    statuses = json.loads((folder / STATUS_FILE).read_text(encoding="utf-8"))
    return (
        problems
        + problems_in_descriptions(folder, template)
        + problems_in_declarations(languages, set(settings["locales"]), statuses)
    )


def main(arguments: list[str]) -> int:
    if arguments != ["check"]:
        sys.stderr.write("usage: python -m repo_checks.po_catalogs check\n")
        return 2
    problems = check(Path.cwd())
    for problem in problems:
        sys.stderr.write(f"{problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
