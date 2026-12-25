"""The checks of the Rust backend stop its lint task (RUST-R29, RUST-R30, ADR-0181).

The tests of `backend-rust/tests/` show that each rule reports its fault. These hold what runs
the rules and turns a report into a failure, which no fault in the workspace can show.
"""

import tomllib
from pathlib import Path

import pytest


@pytest.mark.req("RUST-R29")
def test_the_lint_task_makes_every_warning_an_error_in_every_crate(repository_root: Path) -> None:
    configuration = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))
    lint_task = configuration["tasks"]["lint:rust"]

    assert lint_task["env"]["CARGO_BUILD_WARNINGS"] == "deny"
    assert "cargo clippy --workspace --all-targets --all-features --locked" in lint_task["run"]


@pytest.mark.req("RUST-R30")
def test_the_lint_task_checks_every_rule_on_the_dependencies(repository_root: Path) -> None:
    configuration = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))

    # Without a name of a check, cargo-deny runs them all.
    assert "cargo deny --locked check" in configuration["tasks"]["lint:rust"]["run"]


@pytest.mark.req("RUST-R29")
def test_no_crate_can_allow_itself_unsafe_code_or_escape_the_lints(repository_root: Path) -> None:
    workspace_folder = repository_root / "backend-rust"
    workspace = tomllib.loads((workspace_folder / "Cargo.toml").read_text(encoding="utf-8"))
    lints_by_crate = {
        str(manifest_file.relative_to(workspace_folder)): tomllib.loads(
            manifest_file.read_text(encoding="utf-8")
        ).get("lints")
        for manifest_file in workspace_folder.glob("**/Cargo.toml")
        # The builds hold the faulty crates the Rust tests write.
        if manifest_file.relative_to(workspace_folder).parts[0] not in {"target", "Cargo.toml"}
    }

    # `forbid`, unlike `deny`, refuses an `allow` written in the code.
    assert workspace["workspace"]["lints"]["rust"]["unsafe_code"] == "forbid"
    # Cargo warns about a crate with no `[lints]` table, not about one with a table of its own.
    assert lints_by_crate
    assert {
        crate: lints for crate, lints in lints_by_crate.items() if lints != {"workspace": True}
    } == {}
