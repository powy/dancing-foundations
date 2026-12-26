"""Generate the API client from the committed API document, and check it is fresh (ADR-0120).

The input is `contract/openapi.json`, never a running or imported backend: the client is made by
the pinned `openapi-ts` of `packages/api-client`, from its `openapi-ts.config.ts`. The result is committed in
`packages/api-client/src/generated/`. `check` makes the client again in a temporary folder and fails
when it differs from the committed one, in a file's content, a missing file or a file that should
not be there. That the document itself is fresh is `repo_checks.contract`'s check.
"""

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

# Each takes seconds; a hung tool must fail the check, not hold the job.
TIMEOUT_SECONDS = 180
NO_TYPE_CHECK = "// @ts-nocheck\n"


@dataclass(frozen=True)
class Client:
    """A committed document and the folder of the client generated from it (CTR-R7)."""

    document: Path
    folder: Path


# One entry per committed document: the operator API's client is one more, with its first consumer.
CLIENTS = (Client(Path("contract/openapi.json"), Path("packages/api-client/src/generated")),)


def differences(committed: Path, fresh: Path) -> list[str]:
    """Describe how the committed folder differs from the fresh one; empty when identical."""

    def files(folder: Path) -> dict[Path, bytes]:
        return {
            path.relative_to(folder): path.read_bytes()
            for path in sorted(folder.rglob("*"))
            if path.is_file()
        }

    committed_files = files(committed) if committed.is_dir() else {}
    fresh_files = files(fresh)
    return [
        *(f"missing: {name}" for name in sorted(fresh_files.keys() - committed_files.keys())),
        *(f"unexpected: {name}" for name in sorted(committed_files.keys() - fresh_files.keys())),
        *(
            f"changed: {name}"
            for name in sorted(fresh_files.keys() & committed_files.keys())
            if fresh_files[name] != committed_files[name]
        ),
    ]


def generate(root: Path, document: Path, output: Path) -> None:
    """Write the client for an API document into the folder `output`.

    `document` is relative to `root`, or absolute.
    The input is the file: no backend is imported or started (ADR-0120, rule 2).
    """
    subprocess.run(  # noqa: S603
        [  # noqa: S607
            "pnpm",
            "--dir",
            "packages/api-client",
            "exec",
            "openapi-ts",
            "--file",
            "openapi-ts.config.ts",
            "--input",
            str((root / document).resolve()),
            "--output",
            str(output),
            "--no-log-file",
            "--silent",
        ],
        cwd=root,
        check=True,
        timeout=TIMEOUT_SECONDS,
    )
    mark_generated_files_unchecked(output)


def mark_generated_files_unchecked(output: Path) -> None:
    """Tell `tsc` not to check what the generator writes.

    The generator's own runtime files do not compile under the project's strict options
    (`exactOptionalPropertyTypes`), which stay on for the code we write. The generated code
    is never edited, and the freshness check keeps it identical to the generator's output.
    """
    for path in sorted(output.rglob("*.ts")):
        path.write_text(NO_TYPE_CHECK + path.read_text(encoding="utf-8"), encoding="utf-8")


def write_client(root: Path, client: Client) -> None:
    """Replace the committed client by a fresh one, so a file the document dropped goes too."""
    with tempfile.TemporaryDirectory() as scratch:
        fresh = Path(scratch) / "client"
        generate(root, client.document, fresh)
        if (root / client.folder).exists():
            shutil.rmtree(root / client.folder)
        shutil.copytree(fresh, root / client.folder)


def check_client(root: Path, client: Client) -> list[str]:
    with tempfile.TemporaryDirectory() as scratch:
        fresh = Path(scratch) / "client"
        generate(root, client.document, fresh)
        return differences(root / client.folder, fresh)


def main(arguments: list[str]) -> int:
    root = Path.cwd()
    if arguments == ["generate"]:
        for client in CLIENTS:
            write_client(root, client)
        return 0
    if arguments == ["check"]:
        failed = False
        for client in CLIENTS:
            for problem in check_client(root, client):
                failed = True
                sys.stderr.write(f"{client.folder}: {problem}\n")
        if failed:
            sys.stderr.write("The API client is stale: run `mise run generate:client`.\n")
            return 1
        return 0
    sys.stderr.write("usage: python -m repo_checks.api_client generate|check\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
