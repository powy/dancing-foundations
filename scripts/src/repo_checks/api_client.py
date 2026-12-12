"""Generate the frontend's API client from the application's schema, and check it is fresh (ADR-0029).

The schema comes from `python -m app.export_openapi`, which needs no database or service; the
client is made by the frontend's pinned `openapi-ts` from `frontend/openapi-ts.config.ts`. The
result is committed in `frontend/src/lib/api/generated/`. `check` makes the client again in a
temporary folder and fails when it differs from the committed one, in a file's content, a
missing file or a file that should not be there.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CLIENT_FOLDER = Path("frontend/src/lib/api/generated")
# Each command takes seconds; a hung tool must fail the check, not hold the job.
TIMEOUT_SECONDS = 180
NO_TYPE_CHECK = "// @ts-nocheck\n"
SCHEMA_COMMAND = [
    "uv",
    "run",
    "--locked",
    "--directory",
    "backend",
    "python",
    "-m",
    "app.export_openapi",
]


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


def generate(root: Path, output: Path) -> None:
    """Write the client for the application's current schema into the folder `output`."""
    exported = subprocess.run(  # noqa: S603
        SCHEMA_COMMAND,  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if exported.returncode != 0:
        # The reason (an import error, a bad setting) is in the child's standard error.
        raise RuntimeError(f"The schema export failed:\n{exported.stderr}")
    schema = exported.stdout
    with tempfile.TemporaryDirectory() as scratch:
        schema_file = Path(scratch) / "openapi.json"
        schema_file.write_text(schema, encoding="utf-8")
        subprocess.run(  # noqa: S603
            [  # noqa: S607
                "pnpm",
                "--dir",
                "frontend",
                "exec",
                "openapi-ts",
                "--file",
                "openapi-ts.config.ts",
                "--input",
                str(schema_file),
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


def write_client(root: Path) -> None:
    """Replace the committed client by a fresh one, so a file the schema dropped goes too."""
    with tempfile.TemporaryDirectory() as scratch:
        fresh = Path(scratch) / "client"
        generate(root, fresh)
        if (root / CLIENT_FOLDER).exists():
            shutil.rmtree(root / CLIENT_FOLDER)
        shutil.copytree(fresh, root / CLIENT_FOLDER)


def check_client(root: Path) -> list[str]:
    with tempfile.TemporaryDirectory() as scratch:
        fresh = Path(scratch) / "client"
        generate(root, fresh)
        return differences(root / CLIENT_FOLDER, fresh)


def main(arguments: list[str]) -> int:
    root = Path.cwd()
    if arguments == ["generate"]:
        write_client(root)
        return 0
    if arguments == ["check"]:
        problems = check_client(root)
        for problem in problems:
            sys.stderr.write(f"{CLIENT_FOLDER}: {problem}\n")
        if problems:
            sys.stderr.write("The API client is stale: run `mise run generate:client`.\n")
            return 1
        return 0
    sys.stderr.write("usage: python -m repo_checks.api_client generate|check\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
