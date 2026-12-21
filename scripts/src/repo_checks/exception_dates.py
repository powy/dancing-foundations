"""Every exception to a security scan has a reason and an expiry date (ADR-0078).

Three files hold exceptions: the ignore files of the secret scanner and of the image scanner,
plain lists where the date goes in a comment of a fixed form, and the dependency scanner's
configuration, which has fields for both. An exception whose date is reached, or that has no date, fails the check;
the one standing exception is the license of the packages of `LASTING_LICENSE_EXCEPTIONS` (ADR-0097).
"""

import re
import sys
import tomllib
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

# The secret scanner reads the first of these it finds (ADR-0092).
# "Leak" and not "secret" in the names: CodeQL takes a name with "secret" for a value that
# holds one, and reports the error messages below as secrets written to a log.
LEAK_EXCEPTION_FILES = (".betterleaksignore", ".gitleaksignore")
# The image scanner's default ignore file, one identifier per line like the secret scanner's
# (ADR-0078). Its own `exp:` suffix is not used: one form of date for every plain list.
IMAGE_EXCEPTION_FILE = ".trivyignore"
DEPENDENCY_EXCEPTION_FILE = "osv-scanner.toml"

DATED_COMMENT = re.compile(r"# expires (?P<expiry>[0-9]{4}-[0-9]{2}-[0-9]{2}): \S.*")
# The keys by which an override ignores something, instead of stating a license.
NON_LICENSE_IGNORING_KEYS = (("ignore",), ("vulnerability", "ignore"))
IGNORING_KEYS = (*NON_LICENSE_IGNORING_KEYS, ("license", "ignore"))
# The names the scanner's configuration uses, in their exact spelling.
TABLE_KEYS = ("IgnoredVulns", "PackageOverrides")
ENTRY_KEYS = (
    "id",
    "name",
    "version",
    "ecosystem",
    "group",
    "ignore",
    "vulnerability",
    "license",
    "reason",
    "effectiveUntil",
    "ignoreUntil",
)
SUB_TABLE_KEYS = ("ignore", "override")
# The packages whose license an accepted decision record keeps out of the scan for good (ADR-0097):
# for these, and only for the license, an exception needs a reason and no date. Adding a package
# here takes the record that accepts it; a test reads each record's status.
LASTING_LICENSE_EXCEPTIONS = {
    "psycopg": "ADR-0097",
    "psycopg-binary": "ADR-0097",
    "psycopg-pool": "ADR-0097",
}


def problems_in_leak_exceptions(ignore_file_text: str, today: date) -> list[str]:
    """Return what is wrong with the exceptions of the secret scanner; none when all hold.

    Each entry is a fingerprint line, and the line just above it must read
    `# expires YYYY-MM-DD: <reason>`.
    """
    lines = ignore_file_text.splitlines()
    problems: list[str] = []
    for index, line in enumerate(lines):
        fingerprint = line.strip()
        if not fingerprint or fingerprint.startswith("#"):
            continue
        line_above = lines[index - 1] if index > 0 else ""
        dated_comment = DATED_COMMENT.fullmatch(line_above.strip())
        expiry = _date_written_as(dated_comment["expiry"]) if dated_comment else None
        if expiry is None:
            problems.append(
                f"{fingerprint}: the line above must read '# expires YYYY-MM-DD: <reason>'."
            )
        elif _is_expired(expiry, today):
            problems.append(f"{fingerprint}: the exception expired on {expiry.isoformat()}.")
    return problems


def _is_expired(expiry: date, today: date) -> bool:
    # The date is the first day the exception no longer holds, for both scanners: the
    # dependency scanner stops applying an entry at 00:00 UTC on its `effectiveUntil`.
    return expiry <= today


def _date_written_as(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def problems_in_dependency_exceptions(configuration_text: str, today: date) -> list[str]:
    """Return what is wrong with the exceptions of the dependency scanner; none when all hold.

    An ignored vulnerability, and an override that ignores a package, its vulnerabilities
    or its license, need `reason` and `effectiveUntil`, except the license of the packages of
    `LASTING_LICENSE_EXCEPTIONS`, which needs a reason only. An override that only states a
    package's real license is a correction of data, not an exception: it needs a reason.
    Every override names its package.
    """
    try:
        configuration = tomllib.loads(configuration_text)
    except tomllib.TOMLDecodeError as error:
        return [f"the file cannot be read as TOML: {error}."]
    problems = _misspelled_keys("the file", configuration, TABLE_KEYS)
    for table_name in TABLE_KEYS:
        entries = configuration.get(table_name, [])
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            problems.append(f"{table_name}: write each entry as a [[{table_name}]] table.")
            continue
        for entry in entries:
            problems.extend(_problems_in_entry(table_name, entry, today))
    return problems


def _problems_in_entry(table_name: str, entry: dict[str, Any], today: date) -> list[str]:
    if table_name == "IgnoredVulns":
        name = str(entry.get("id", "an ignored vulnerability without id"))
        return _misspelled_keys(name, entry, ENTRY_KEYS) + _problems_in_reason_and_date(
            name, entry, today, needs_a_date=True
        )
    package = entry.get("name")
    name = package if isinstance(package, str) and package else "an override without name"
    problems = _misspelled_keys(name, entry, ENTRY_KEYS)
    for sub_table_name in ("vulnerability", "license"):
        sub_table = entry.get(sub_table_name)
        if isinstance(sub_table, dict):
            problems.extend(_misspelled_keys(name, sub_table, SUB_TABLE_KEYS))
    if name != package:
        # The scanner applies an override without name to every package: a global
        # deactivation, which no exception may be (ADR-0078).
        problems.append(f"{name}: add name, the one package it concerns.")
    # Anything but an absent or false value counts: a doubt must not drop the date.
    ignores_something = any(_value_at(entry, keys) not in (None, False) for keys in IGNORING_KEYS)
    problems.extend(
        _problems_in_reason_and_date(
            name,
            entry,
            today,
            needs_a_date=ignores_something and not _is_a_lasting_license_exception(entry),
        )
    )
    return problems


def _is_a_lasting_license_exception(entry: dict[str, Any]) -> bool:
    """Tell whether an accepted record keeps this package's license out of the scan.

    It holds only when the entry ignores nothing but the license, of a listed PyPI package.
    """
    return (
        entry.get("name") in LASTING_LICENSE_EXCEPTIONS
        and entry.get("ecosystem") == "PyPI"
        and _value_at(entry, ("license", "ignore")) is True
        and all(_value_at(entry, keys) in (None, False) for keys in NON_LICENSE_IGNORING_KEYS)
    )


def _misspelled_keys(name: str, table: dict[str, Any], known_keys: tuple[str, ...]) -> list[str]:
    """Refuse a key the scanner would read and this check would not.

    The scanner matches key names whatever their capitals; this check reads exact names.
    """
    # `casefold`, as the scanner folds: it also reads a long s (ſ) as an s.
    spelling_of = {known_key.casefold(): known_key for known_key in known_keys}
    return [
        f"{name}: write '{key}' as '{spelling_of[key.casefold()]}'."
        for key in table
        if key not in known_keys and key.casefold() in spelling_of
    ]


def _value_at(entry: dict[str, Any], keys: tuple[str, ...]) -> object:
    value: object = entry
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _problems_in_reason_and_date(
    name: str, entry: dict[str, Any], today: date, *, needs_a_date: bool
) -> list[str]:
    problems: list[str] = []
    reason = entry.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        problems.append(f"{name}: add a reason.")
    expiry = entry.get("effectiveUntil")
    if isinstance(expiry, datetime):
        expiry = expiry.date()
    if isinstance(expiry, date):
        if _is_expired(expiry, today):
            problems.append(f"{name}: the exception expired on {expiry.isoformat()}.")
    elif needs_a_date or expiry is not None:
        problems.append(f"{name}: add effectiveUntil = YYYY-MM-DD, a date and not a text.")
    return problems


def main(arguments: list[str], today: date) -> int:
    """Check the exception files of the repository given as the only argument."""
    if len(arguments) != 1:
        sys.stderr.write("exception dates: give the repository's folder as the only argument.\n")
        return 1
    repository_root = Path(arguments[0])
    problems: list[str] = []
    for file_name in (*LEAK_EXCEPTION_FILES, IMAGE_EXCEPTION_FILE):
        text = _text_of(repository_root / file_name)
        if text is not None:
            problems.extend(
                f"{file_name}: {problem}" for problem in problems_in_leak_exceptions(text, today)
            )
    text = _text_of(repository_root / DEPENDENCY_EXCEPTION_FILE)
    if text is not None:
        problems.extend(
            f"{DEPENDENCY_EXCEPTION_FILE}: {problem}"
            for problem in problems_in_dependency_exceptions(text, today)
        )
    for problem in problems:
        # `::error::` shows the sentence on the pull request's page, not only in the log.
        # The files' own text is in the sentence: escaped, it cannot start another command.
        escaped = problem.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        sys.stderr.write(f"::error::exception dates: {escaped}\n")
    if problems:
        sys.stderr.write("See ADR-0078, blocking policy.\n")
        return 1
    sys.stdout.write(
        "Every exception to a security scan has a reason and a date not yet reached.\n"
    )
    return 0


def _text_of(exception_file: Path) -> str | None:
    if not exception_file.is_file():
        return None
    return exception_file.read_text(encoding="utf-8-sig", errors="replace")


if __name__ == "__main__":
    # The clock is read here, at the edge: the checks above receive the date.
    # The one read of the clock: the entry point of a repository check, not the application.
    sys.exit(main(sys.argv[1:], datetime.now(UTC).date()))  # noqa: TID251
