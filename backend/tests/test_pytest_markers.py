"""The pytest configuration declares the project's markers and refuses any other (ADR-0030)."""

import subprocess
import sys
from pathlib import Path


def run_pytest_on(
    backend_root: Path, folder: Path, test_source: str
) -> subprocess.CompletedProcess[str]:
    (folder / "test_example.py").write_text(test_source, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--config-file",
            str(backend_root / "pyproject.toml"),
            "--rootdir",
            str(folder),
            "--basetemp",
            str(folder / "basetemp"),
            "-p",
            "no:cacheprovider",
            str(folder / "test_example.py"),
        ],
        capture_output=True,
        text=True,
        cwd=folder,
        check=False,
    )


def test_the_declared_markers_are_accepted(backend_root: Path, tmp_path: Path) -> None:
    completed = run_pytest_on(
        backend_root,
        tmp_path,
        "import pytest\n\n\n"
        '@pytest.mark.req("RFD-R1")\n'
        "@pytest.mark.real_commit\n"
        "def test_marked() -> None:\n"
        "    assert True\n",
    )

    assert completed.returncode == 0, completed.stdout


def test_a_misspelled_marker_fails_instead_of_being_ignored(
    backend_root: Path, tmp_path: Path
) -> None:
    completed = run_pytest_on(
        backend_root,
        tmp_path,
        "import pytest\n\n\n"
        '@pytest.mark.reqq("RFD-R1")\n'
        "def test_marked() -> None:\n"
        "    assert True\n",
    )

    assert completed.returncode != 0
    assert (
        "'reqq' not found in `markers` configuration option" in completed.stdout + completed.stderr
    )
