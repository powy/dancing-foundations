"""Run the consumer project against the built authentication package, alone (ADR-0073).

The steps: build the package's wheel; make a virtual environment in a temporary folder; install
into it the wheel, the consumer application and their declared dependencies, and nothing else;
run the scenarios with the interpreter in isolated mode (`-I`), from another folder, with no
`PYTHONPATH`. No source of the repository is then reachable: the package comes from the wheel's
copy in `site-packages`, as in a project that depends on a published version.

Needs the test database server (`mise run services:test`). Standard library only.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

CONSUMER = Path(__file__).resolve().parent
PACKAGE = CONSUMER.parent
PYTHON_VERSION = (PACKAGE / ".python-version").read_text(encoding="utf-8").strip()


def run(command: list[str], *, environment: dict[str, str], folder: Path) -> None:
    print("+", " ".join(command), flush=True)  # noqa: T201
    subprocess.run(command, check=True, cwd=folder, env=environment)  # noqa: S603


def main() -> int:
    # The shell's own variables and the services' settings stay; no PYTHONPATH reaches the run.
    environment = {
        name: value
        for name, value in os.environ.items()  # noqa: TID251 - a runner of tests
        if name != "PYTHONPATH"
    }
    environment.pop("VIRTUAL_ENV", None)
    with tempfile.TemporaryDirectory(prefix="consumer-test-") as temporary:
        work = Path(temporary)
        sdists, wheels, venv = work / "sdists", work / "wheels", work / "venv"
        run(
            ["uv", "build", "--sdist", "--out-dir", str(sdists), str(PACKAGE)],
            environment=environment,
            folder=work,
        )
        # The wheel is built from the source distribution, as an installer would.
        run(
            [
                "uv",
                "build",
                "--wheel",
                "--out-dir",
                str(wheels),
                str(next(sdists.glob("*.tar.gz"))),
            ],
            environment=environment,
            folder=work,
        )
        run(
            ["uv", "venv", "--python", PYTHON_VERSION, str(venv)],
            environment=environment,
            folder=work,
        )
        interpreter = str(venv / "bin" / "python")
        # The wheel is named by its path: no index can supply another `foundation-auth`.
        run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                interpreter,
                str(next(wheels.glob("foundation_auth-*.whl"))),
                f"{CONSUMER}[test]",
            ],
            environment=environment,
            folder=work,
        )
        # Isolated mode: neither the current folder nor a variable puts a path on `sys.path`.
        run(
            [
                interpreter,
                "-I",
                "-m",
                "pytest",
                "-c",
                str(CONSUMER / "pyproject.toml"),
                "--rootdir",
                str(CONSUMER),
                "-p",
                "no:cacheprovider",
                *sys.argv[1:],
                str(CONSUMER / "tests"),
            ],
            environment=environment,
            folder=work,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
