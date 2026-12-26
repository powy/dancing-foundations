"""Tool versions are exact and written in one place per tool (ADR-0012, ADR-0035)."""

import json
import re
import tomllib
from pathlib import Path

import pytest

FOLDERS_NEVER_SEARCHED = frozenset({".git", ".venv", "node_modules"})
EXACT_VERSION = re.compile(r"\d+\.\d+\.\d+")


def is_exact_version(version_request: str) -> bool:
    return EXACT_VERSION.fullmatch(version_request) is not None


def python_version_files(repository_root: Path) -> list[Path]:
    found_files: list[Path] = []
    for folder, subfolder_names, file_names in repository_root.walk():
        subfolder_names[:] = [
            name for name in subfolder_names if name not in FOLDERS_NEVER_SEARCHED
        ]
        if ".python-version" in file_names:
            found_files.append(folder / ".python-version")
    return sorted(found_files)


@pytest.mark.parametrize("version_request", ["0.13.13", "24.11.1", "2026.12.5"])
def test_a_full_version_number_is_exact(version_request: str) -> None:
    assert is_exact_version(version_request)


@pytest.mark.parametrize(
    "version_request",
    [
        "latest",
        "lts",
        "24",
        "3.14",
        ">=0.13.13",
        "~0.13.13",
        "0.13.x",
        "0.13.13 ",
        "prefix:0.13",
        "",
    ],
)
def test_a_range_or_an_alias_is_not_exact(version_request: str) -> None:
    assert not is_exact_version(version_request)


@pytest.mark.parametrize("configuration_file", ["mise.toml", "backend-rust/mise.toml"])
def test_every_mise_tool_is_pinned_to_an_exact_version(
    repository_root: Path, configuration_file: str
) -> None:
    mise_configuration = tomllib.loads(
        (repository_root / configuration_file).read_text(encoding="utf-8")
    )

    tools = mise_configuration["tools"]

    assert tools, "mise.toml pins no tool"
    inexact_tools = {
        name: request for name, request in tools.items() if not is_exact_version(str(request))
    }
    assert inexact_tools == {}


def test_every_python_version_file_holds_the_same_exact_version(repository_root: Path) -> None:
    # uv reads `.python-version` from each project's own folder, so there is one file per
    # Python project; ADR-0012 wants one number for the repository.
    versions_by_file = {
        str(version_file.relative_to(repository_root)): version_file.read_text(
            encoding="utf-8"
        ).strip()
        for version_file in python_version_files(repository_root)
    }

    assert versions_by_file, "no .python-version file found"
    inexact_versions = {
        name: version for name, version in versions_by_file.items() if not is_exact_version(version)
    }
    assert inexact_versions == {}
    assert len(set(versions_by_file.values())) == 1, versions_by_file


def test_the_rust_version_is_exact_and_the_manifest_states_the_same(repository_root: Path) -> None:
    folder = repository_root / "backend-rust"
    toolchain = tomllib.loads((folder / "rust-toolchain.toml").read_text(encoding="utf-8"))
    manifest = tomllib.loads((folder / "Cargo.toml").read_text(encoding="utf-8"))

    version = toolchain["toolchain"]["channel"]
    assert is_exact_version(version)
    assert manifest["workspace"]["package"]["rust-version"] == version
    # An entry in a `mise.toml` would override the toolchain file (ADR-0181).
    for configuration_file in (repository_root / "mise.toml", folder / "mise.toml"):
        assert "rust" not in tomllib.loads(configuration_file.read_text(encoding="utf-8"))["tools"]


def test_the_package_manager_field_of_the_workspace_is_the_pnpm_that_mise_pins(
    repository_root: Path,
) -> None:
    # Build services read the root `package.json`; mise pins the tool (ADR-0102, rule 7).
    tools = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))["tools"]
    package = json.loads((repository_root / "package.json").read_text(encoding="utf-8"))
    assert package["packageManager"] == f"pnpm@{tools['pnpm']}"
