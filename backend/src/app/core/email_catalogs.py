"""The texts of the emails, read from the gettext catalogs of `contract/emails/` (ADR-0076, CTR-R23).

Every backend reads the same catalogs; the layout stays in each backend. A text is found by its
English source, in the catalog of the email's language; a language with no catalog, or a text a
catalog does not translate, falls back to the English source, so an email is never empty. A text
uses named values only (`%(name)s`). The catalogs are checked in CI (`repo_checks.po_catalogs`), so
the reader here is small: it understands the `msgid` and `msgstr` pairs the checker accepts and
nothing else.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

# `backend/src/app/core/` is five levels under the root of the repository, and of the image
# (`/app`), where `contract/emails/` is copied.
CATALOG_DIRECTORY = Path(__file__).resolve().parents[4] / "contract" / "emails"
CATALOG_FILE = Path("LC_MESSAGES") / "messages.po"
KEYWORD = re.compile(r"^(msgid|msgstr)\s+(\".*\")$")
ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


@dataclass(frozen=True)
class Catalog:
    """The translations of one language, by English source text."""

    translations: Mapping[str, str]

    def text(self, source: str, **values: object) -> str:
        """The text in this language with its named values, or the source when untranslated."""
        template = self.translations.get(source) or source
        return template % values


def unquote(quoted: str) -> str:
    body = quoted[1:-1]
    return re.sub(r"\\(.)", lambda found: ESCAPES.get(found.group(1), found.group(0)), body)


def parse_catalog(content: str) -> dict[str, str]:
    """The `msgid` to `msgstr` pairs of a `.po` file, without the header and the empty ones."""
    pairs: dict[str, str] = {}
    key: str | None = None
    current: str | None = None
    parts: dict[str, list[str]] = {"msgid": [], "msgstr": []}

    def close() -> None:
        nonlocal key
        if key is not None and (source := "".join(parts["msgid"])):
            pairs[source] = "".join(parts["msgstr"])
        parts["msgid"], parts["msgstr"], key = [], [], None

    for line in content.splitlines():
        stripped = line.strip()
        if match := KEYWORD.match(stripped):
            if match.group(1) == "msgid":
                close()
                key = "open"
            current = match.group(1)
            parts[current].append(unquote(match.group(2)))
        elif stripped.startswith('"') and current is not None:
            parts[current].append(unquote(stripped))
    close()
    return pairs


@cache
def load_catalog(language: str, directory: Path = CATALOG_DIRECTORY) -> Catalog:
    """The catalog of `language`; an empty one (every text is its English source) if none exists."""
    # A language code is a folder name: only the shapes of `ENABLED_LOCALES` reach the disk.
    if not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", language):
        return Catalog({})
    # `fr-CA` reads the catalog of `fr` when it has none of its own.
    for name in dict.fromkeys((language, language.split("-")[0])):
        path = directory / name / CATALOG_FILE
        if path.is_file():
            return Catalog(parse_catalog(path.read_text("utf-8")))
    return Catalog({})
