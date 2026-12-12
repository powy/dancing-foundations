"""Release flags and their cleanup comments agree, and old flags are reported (ADR-0089).

Blocking: every flag declared in the backend's flag list has at least one cleanup comment
(`FLAG-CLEANUP(<name>): <what to remove>`), and every such comment names a declared flag.
Non-blocking: a flag whose declaring commit is older than eight weeks is listed as a warning.
Its age comes from git history, so nobody writes a date; the job fetches the history it needs.
"""

import ast
import re
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

FLAGS_FILE = "backend/src/app/core/flags.py"
DEFINITION_CLASS = "FlagDefinition"
MAX_AGE = timedelta(weeks=8)
# The decision record and the guides write the pattern with a placeholder (`<name>`), which
# this does not match; the tests of this check build their examples at run time.
CLEANUP_COMMENT = re.compile(r"FLAG-CLEANUP\((?P<name>[A-Za-z0-9_-]+)\):\s*\S")
# Where the pattern is written to explain it, and the tests of this check.
# Also the files whose change starts no lint job (`ci_plan.py`): a comment there would be read
# by a later pull request that did not write it.
EXCLUDED_PREFIXES = ("docs/", "scripts/tests/", "infra/", ".env.example", "renovate.json")
EXCLUDED_SUFFIXES = (".md",)


def declared_flags(flags_source: str) -> list[str]:
    """Return the names of the flags the file declares, in order.

    A declaration is a call of `FlagDefinition` whose name is a text literal, given first or
    as `name=`. Anything else cannot be read without running the code, so it is refused.
    """
    names: list[str] = []
    for node in ast.walk(ast.parse(flags_source)):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == DEFINITION_CLASS
        ):
            continue
        name_nodes = [node.args[0]] if node.args else []
        name_nodes += [keyword.value for keyword in node.keywords if keyword.arg == "name"]
        literal = name_nodes[0] if name_nodes else None
        if not (isinstance(literal, ast.Constant) and isinstance(literal.value, str)):
            message = f"line {node.lineno}: write the flag's name as a text literal"
            raise ValueError(message)
        names.append(literal.value)
    return names


def cleanup_comments(files: Mapping[str, str]) -> dict[str, list[str]]:
    """Return, for each flag name a cleanup comment cites, the places (`path:line`) that cite it."""
    places: dict[str, list[str]] = {}
    for path in sorted(files):
        if path.startswith(EXCLUDED_PREFIXES) or path.endswith(EXCLUDED_SUFFIXES):
            continue
        for number, line in enumerate(files[path].splitlines(), start=1):
            for comment in CLEANUP_COMMENT.finditer(line):
                places.setdefault(comment["name"], []).append(f"{path}:{number}")
    return places


def problems_in_flags(declared: list[str], cited: Mapping[str, list[str]]) -> list[str]:
    """Return what is wrong between the declarations and the comments; none when they agree."""
    problems = [
        f"{name} is declared and has no FLAG-CLEANUP({name}) comment: mark every line that "
        "exists only for the flag, its declaration included."
        for name in declared
        if name not in cited
    ]
    problems.extend(
        f"{place} names the flag {name}, which {FLAGS_FILE} does not declare: declare it, "
        "or remove the comment."
        for name, places in cited.items()
        if name not in declared
        for place in places
    )
    duplicates = sorted({name for name in declared if declared.count(name) > 1})
    problems.extend(f"{name} is declared more than once." for name in duplicates)
    return problems


def stale_flags(first_declared: Mapping[str, datetime], now: datetime) -> list[str]:
    """Return a warning for each flag declared more than eight weeks before `now`."""
    return [
        f"{name} has been declared since {declared.date().isoformat()} "
        f"({(now - declared).days // 7} weeks): remove it, or say why it stays."
        for name, declared in sorted(first_declared.items())
        if now - declared > MAX_AGE
    ]


def _git(repository_root: Path, *arguments: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", *arguments],  # noqa: S607
        cwd=repository_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def tracked_texts(repository_root: Path) -> dict[str, str]:
    """Read every tracked file as text."""
    texts: dict[str, str] = {}
    for path in _git(repository_root, "ls-files", "-z").split("\0"):
        file = repository_root / path
        if not path or not file.is_file():
            continue
        # A file that is not text reads as noise, which holds no comment.
        texts[path] = file.read_text(encoding="utf-8", errors="replace")
    return texts


def first_declaration_dates(repository_root: Path, names: list[str]) -> dict[str, datetime]:
    """Return the date of the first commit that wrote each flag's name in the flag list.

    A flag with no such commit yet (not committed) has no date, so it is not old.
    """
    dates: dict[str, datetime] = {}
    for name in names:
        # The double quotes are part of the search text (no shell reads them): the name as a
        # text literal, so a flag whose name is the start of another's is not matched by it.
        history = _git(
            repository_root,
            "log",
            "--reverse",
            "--format=%aI",
            f'-S"{name}"',
            "--",
            FLAGS_FILE,
        ).splitlines()
        if history:
            dates[name] = datetime.fromisoformat(history[0]).astimezone(UTC)
    return dates


def main(arguments: list[str], now: datetime) -> int:
    """Check the repository given as the only argument; return the exit code."""
    if len(arguments) != 1:
        sys.stderr.write("flag cleanup: give the repository's folder as the only argument.\n")
        return 1
    repository_root = Path(arguments[0])
    flags_file = repository_root / FLAGS_FILE
    if not flags_file.is_file():
        # A missing list means the check read nothing: it must not pass.
        sys.stderr.write(f"::error::flag cleanup: {FLAGS_FILE} not found.\n")
        return 1
    try:
        declared = declared_flags(flags_file.read_text(encoding="utf-8"))
    except (SyntaxError, ValueError) as error:
        sys.stderr.write(f"::error::flag cleanup: {FLAGS_FILE}: {error}.\n")
        return 1
    problems = problems_in_flags(declared, cleanup_comments(tracked_texts(repository_root)))
    for problem in problems:
        sys.stderr.write(f"::error::flag cleanup: {problem}\n")
    for warning in stale_flags(first_declaration_dates(repository_root, declared), now):
        # A warning never fails the job: a date must not block an unrelated pull request.
        sys.stdout.write(f"::warning::flag cleanup: {warning}\n")
    if problems:
        sys.stderr.write("See ADR-0089, point 8.\n")
        return 1
    sys.stdout.write(f"{len(declared)} declared flag(s); every one has its cleanup comment.\n")
    return 0


if __name__ == "__main__":
    # The one read of the clock: the entry point of a repository check, not the application.
    sys.exit(main(sys.argv[1:], datetime.now(UTC)))  # noqa: TID251
