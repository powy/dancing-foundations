"""Renovate proposes dependency updates; a person decides each one (ADR-0038).

`renovate.json` holds the policy, and Renovate's own validator reads it in CI: these tests
hold what the validator cannot know, the choices of this project.
"""

import json
import re
import tomllib
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import pytest
from workflows import read_workflow

from repo_checks.ci_plan import jobs_for_changed_paths

# Renovate's image, named by version and by digest: a tag can be moved.
VALIDATOR_IMAGE = re.compile(
    r"docker://ghcr\.io/renovatebot/renovate:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}"
)


@pytest.fixture
def renovate_configuration(repository_root: Path) -> dict[str, Any]:
    configuration = json.loads((repository_root / "renovate.json").read_text(encoding="utf-8"))
    assert isinstance(configuration, dict)
    return configuration


def every_value_of(key: str, value: object) -> list[object]:
    """Return what `key` holds, wherever it appears: rules nest at several depths."""
    if isinstance(value, dict):
        found = [value[key]] if key in value else []
        return found + [item for child in value.values() for item in every_value_of(key, child)]
    if isinstance(value, list):
        return [item for child in value for item in every_value_of(key, child)]
    return []


def test_titles_are_conventional_commits(renovate_configuration: dict[str, Any]) -> None:
    # Left to itself, Renovate guesses from the history; the title check would then fail.
    assert renovate_configuration["semanticCommits"] == "enabled"
    assert "config:recommended" in renovate_configuration["extends"]


def test_a_release_is_proposed_only_after_a_few_days(
    renovate_configuration: dict[str, Any],
) -> None:
    # A compromised release is usually found before it is adopted (ADR-0078).
    assert renovate_configuration["minimumReleaseAge"] == "3 days"


def test_updates_arrive_once_a_week(renovate_configuration: dict[str, Any]) -> None:
    # Early on Monday, UTC.
    assert renovate_configuration["schedule"] == ["* 0-3 * * 1"]


def test_a_security_fix_is_proposed_without_waiting_for_a_github_setting(
    renovate_configuration: dict[str, Any],
) -> None:
    # Renovate reads the advisories itself; its security updates skip the schedule and
    # the waiting period.
    assert renovate_configuration["osvVulnerabilityAlerts"] is True


def test_nothing_merges_without_a_person_reading_it(
    renovate_configuration: dict[str, Any],
) -> None:
    # The allow-list of ADR-0038 is empty. Adding to it changes this test.
    assert renovate_configuration["automerge"] is False
    assert every_value_of("automerge", renovate_configuration) == [False]
    assert every_value_of("ignoreTests", renovate_configuration) == []
    assert not [preset for preset in renovate_configuration["extends"] if "automerge" in preset]
    # The label that sends a pull request to the queue is a person's to add (ADR-0093).
    for key in ("labels", "addLabels"):
        for labels in every_value_of(key, renovate_configuration):
            assert isinstance(labels, list)
            assert "queue" not in labels


def test_actions_stay_pinned_by_commit(renovate_configuration: dict[str, Any]) -> None:
    assert "helpers:pinGitHubActionDigests" in renovate_configuration["extends"]


def test_the_lockfile_is_never_refreshed_as_a_whole(
    renovate_configuration: dict[str, Any],
) -> None:
    # A refresh lets the package manager take the newest release of every indirect
    # dependency, without the waiting period.
    assert every_value_of("lockFileMaintenance", renovate_configuration) == []
    assert not [
        preset for preset in renovate_configuration["extends"] if "maintainLockFiles" in preset
    ]


def test_renovate_leaves_a_pull_request_alone_once_it_is_sent_to_the_queue(
    renovate_configuration: dict[str, Any],
) -> None:
    # The label stays after a push: the queue would merge the new commits unread
    # (ADR-0093).
    assert renovate_configuration["stopUpdatingLabel"] == "queue"


def test_uv_and_its_build_backend_move_together(
    renovate_configuration: dict[str, Any],
) -> None:
    # `uv` in `mise.toml` and `uv_build` in `pyproject.toml` are one release.
    groups = [
        rule for rule in renovate_configuration["packageRules"] if rule.get("groupName") == "uv"
    ]

    assert len(groups) == 1
    assert set(groups[0]["matchPackageNames"]) >= {"uv", "uv_build"}


def test_the_opentelemetry_packages_move_together(
    renovate_configuration: dict[str, Any],
) -> None:
    # ADR-0050: the SDK and the instrumentations are pinned to a matching set.
    groups = [
        rule
        for rule in renovate_configuration["packageRules"]
        if rule.get("groupName") == "opentelemetry"
    ]

    assert len(groups) == 1
    assert groups[0]["matchPackageNames"] == ["opentelemetry-*"]


def test_the_opentelemetry_crates_move_together(
    renovate_configuration: dict[str, Any], repository_root: Path
) -> None:
    # ADR-0181: one version of the SDK goes with one version of its bridge to `tracing`.
    # Renovate applies the last rule that matches, so this one is after the Python one.
    rule = renovate_configuration["packageRules"][-1]
    manifest = tomllib.loads((repository_root / "backend-rust" / "Cargo.toml").read_text())
    crates = [name for name in manifest["workspace"]["dependencies"] if "opentelemetry" in name]

    assert rule["groupName"] == "opentelemetry (rust)"
    assert rule["matchManagers"] == ["cargo"]
    assert len(crates) >= 5
    for crate in crates:
        assert any(fnmatchcase(crate, pattern) for pattern in rule["matchPackageNames"]), crate


def test_a_change_to_the_configuration_is_validated() -> None:
    assert jobs_for_changed_paths(["renovate.json"]) == {"renovate", "unit", "security"}


def test_renovates_own_validator_reads_the_configuration(repository_root: Path) -> None:
    workflow = read_workflow(repository_root / ".github" / "workflows" / "ci.yml")
    validations = [
        step
        for step in workflow["jobs"]["renovate"]["steps"]
        if VALIDATOR_IMAGE.fullmatch(str(step.get("uses", "")))
    ]

    assert len(validations) == 1
    # `--strict` also fails on an option Renovate has renamed.
    assert validations[0]["with"] == {
        "entrypoint": "renovate-config-validator",
        "args": "--strict",
    }
