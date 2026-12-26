"""The `contract/` folder: the committed API documents and what may be in the folder (ADR-0120).

`generate` writes each committed document from the FastAPI application, which is imported:
no database and no open port. `check` fails when a committed document differs from what the
code produces, and when the folder holds a file it should not.
"""

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

CONTRACT_FOLDER = Path("contract")
# Each command takes seconds; a hung tool must fail the check, not hold the job.
TIMEOUT_SECONDS = 180
# The one list of names CTR-R1 allows at the top of the folder. A name the base does not use yet is
# reserved: its folder or file arrives with the slice that writes it.
ALLOWED_NAMES = (
    "README.md",
    "openapi.json",
    "openapi-operator.json",
    "releases",
    "problem-codes.json",
    "behavior-cases.md",
    "stored-formats.md",
    "auth-vectors.json",
    "schema.sql",
    "schema-exclusions",
    "settings.md",
    "commands.md",
    "conformance.env",
    "emails",
)
# The folder belongs to no backend: no program may live in it, so nothing can import backend code.
DATA_SUFFIXES = (".json", ".md", ".txt", ".sql", ".env", ".po", ".pot")


@dataclass(frozen=True)
class Document:
    """A committed API document and the command that prints what the code produces."""

    path: Path
    schema_command: tuple[str, ...]


EXPORT_COMMAND = ("uv", "run", "--locked", "--directory", "backend", "python", "-m")
DOCUMENTS = (
    Document(CONTRACT_FOLDER / "openapi.json", (*EXPORT_COMMAND, "app.export_openapi")),
    # The operators' API is another application of the same backend (ADR-0114, ADR-0120).
    Document(
        CONTRACT_FOLDER / "openapi-operator.json",
        (*EXPORT_COMMAND, "app.export_openapi", "operator"),
    ),
)


def produce(root: Path, document: Document) -> str:
    """Return the text the code produces for this document."""
    exported = subprocess.run(  # noqa: S603
        document.schema_command,
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if exported.returncode != 0:
        # The reason (an import error, a bad setting) is in the child's standard error.
        raise RuntimeError(f"The schema export failed:\n{exported.stderr}")
    return exported.stdout


def stale_documents(root: Path, documents: tuple[Document, ...]) -> list[str]:
    """Name each committed document that is missing or differs from what the code produces."""
    problems = []
    for document in documents:
        path = root / document.path
        if not path.is_file():
            problems.append(f"missing: {document.path}")
        elif path.read_text(encoding="utf-8") != produce(root, document):
            problems.append(f"changed: {document.path}")
    return problems


def folder_problems(root: Path) -> list[str]:
    """Name what the folder holds that CTR-R1 does not allow, or its README does not say."""
    folder = root / CONTRACT_FOLDER
    if not folder.is_dir():
        return [f"missing: {CONTRACT_FOLDER}"]
    readme = folder / "README.md"
    readme_text = readme.read_text(encoding="utf-8") if readme.is_file() else ""
    problems = [] if readme.is_file() else [f"missing: {CONTRACT_FOLDER / 'README.md'}"]
    for entry in sorted(folder.iterdir()):
        if entry.name not in ALLOWED_NAMES:
            problems.append(f"unexpected: {CONTRACT_FOLDER / entry.name}")
    problems += [
        f"not in the README: {CONTRACT_FOLDER / name}"
        for name in ALLOWED_NAMES
        if name != "README.md" and f"`{name}" not in readme_text
    ]
    problems += [
        f"not a data file in the contract folder: {path.relative_to(root)}"
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.suffix not in DATA_SUFFIXES
    ]
    return problems


def write_documents(root: Path, documents: tuple[Document, ...]) -> None:
    for document in documents:
        path = root / document.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(produce(root, document), encoding="utf-8")


def main(arguments: list[str]) -> int:
    root = Path.cwd()
    if arguments == ["generate"]:
        write_documents(root, DOCUMENTS)
        return 0
    if arguments == ["check"]:
        problems = folder_problems(root) + stale_documents(root, DOCUMENTS)
        for problem in problems:
            sys.stderr.write(f"{CONTRACT_FOLDER}: {problem}\n")
        if problems:
            sys.stderr.write("The contract is stale: run `mise run generate:contract`.\n")
            return 1
        return 0
    sys.stderr.write("usage: python -m repo_checks.contract generate|check\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
