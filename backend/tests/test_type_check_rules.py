"""mypy runs in strict mode on the backend, with the checks of the project (ADR-0014).

Each case is a small file holding one deliberate fault, checked with the backend's own
configuration; the test names the error code mypy must report on it.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

FAULTY_CODE = [
    pytest.param(
        "def double(number):\n    return number * 2\n",
        {"no-untyped-def"},
        id="function without types (strict)",
    ),
    pytest.param(
        "from app.core.config import Settings\n\n\n"
        "def read_unknown_setting(settings: Settings) -> object:\n"
        "    value: object = settings.unknown\n"
        "    return value\n",
        {"attr-defined"},
        id="a setting that does not exist",
    ),
    pytest.param(
        "from app.core.config import Environment, Settings\n\n\n"
        "def read_settings() -> Settings:\n"
        "    return Settings(environment=Environment.TEST, unknown_setting=1)\n",
        {"call-arg"},
        id="a setting that does not exist, given to the constructor (pydantic plugin)",
    ),
    pytest.param(
        "def describe(number: int) -> str:\n"
        "    if isinstance(number, int):\n"
        '        return "a number"\n'
        '    return "something else"\n',
        {"unreachable"},
        id="unreachable code",
    ),
    pytest.param(
        'LIMIT: int = "three"  # type: ignore\n',
        {"ignore-without-code"},
        id="type error silenced without its code",
    ),
]


def reported_error_codes(backend_root: Path, folder: Path, source: str) -> set[str]:
    checked_file = folder / "example.py"
    checked_file.write_text(source, encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "mypy",
            "--config-file",
            str(backend_root / "pyproject.toml"),
            "--output",
            "json",
            "--cache-dir",
            str(folder / "mypy-cache"),
            str(checked_file),
        ],
        capture_output=True,
        text=True,
        cwd=backend_root,
        check=False,
    )
    assert completed.returncode in {0, 1}, completed.stderr
    return {
        str(json.loads(line)["code"])
        for line in completed.stdout.splitlines()
        if line.startswith("{")
    }


@pytest.mark.parametrize(("source", "expected_codes"), FAULTY_CODE)
def test_a_fault_is_reported_with_its_error_code(
    backend_root: Path, tmp_path: Path, source: str, expected_codes: set[str]
) -> None:
    assert reported_error_codes(backend_root, tmp_path, source) == expected_codes


def test_code_without_fault_is_not_reported(backend_root: Path, tmp_path: Path) -> None:
    source = "def double(number: int) -> int:\n    return number * 2\n"

    assert reported_error_codes(backend_root, tmp_path, source) == set()
