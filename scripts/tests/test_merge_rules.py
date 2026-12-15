"""`main` moves only through pull requests; the queue merges them, one merge commit each
(ADR-0043, ADR-0048, ADR-0093).

Three files hold these rules: `.mergify.yml` for the queue, and two rulesets of `main`
in `.github/rulesets/`, as they are sent to GitHub. These tests keep the files, and the
names of the checks they wait for, in step with the workflows. A third ruleset, on code
scanning alerts, has its tests in `test_codeql_workflow.py`.
"""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from workflows import read_workflow, workflow_files

# The checks a pull request needs before it can enter the queue or merge.
REQUIRED_CHECKS = {"checks", "pr-text"}
# GitHub's own check on CodeQL's alerts, not a job of a workflow. The queue waits for it so
# that a pull request the code scanning ruleset would refuse is never queued (ADR-0095).
CODE_SCANNING_CHECK = "CodeQL"
# GitHub's identifiers of the two applications the rulesets name.
GITHUB_ACTIONS_APPLICATION = 15368
MERGIFY_APPLICATION = 10562
DEFAULT_BRANCH_ONLY = {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}


@pytest.fixture
def queue_configuration(repository_root: Path) -> dict[str, Any]:
    configuration = yaml.safe_load((repository_root / ".mergify.yml").read_text(encoding="utf-8"))
    assert isinstance(configuration, dict)
    return configuration


@pytest.fixture
def queue_rule(queue_configuration: dict[str, Any]) -> dict[str, Any]:
    queue_rules = queue_configuration["queue_rules"]
    assert len(queue_rules) == 1, "one queue: a second one could merge what the first refuses"
    rule = queue_rules[0]
    assert isinstance(rule, dict)
    return rule


def read_ruleset(repository_root: Path, file_name: str) -> dict[str, Any]:
    ruleset_file = repository_root / ".github" / "rulesets" / file_name
    ruleset = json.loads(ruleset_file.read_text(encoding="utf-8"))
    assert isinstance(ruleset, dict)
    return ruleset


@pytest.fixture
def history_ruleset(repository_root: Path) -> dict[str, Any]:
    return read_ruleset(repository_root, "main-history.json")


@pytest.fixture
def pull_request_ruleset(repository_root: Path) -> dict[str, Any]:
    return read_ruleset(repository_root, "main-pull-requests.json")


def rule_of_type(ruleset: dict[str, Any], rule_type: str) -> dict[str, Any]:
    rules = [rule for rule in ruleset["rules"] if rule["type"] == rule_type]
    assert len(rules) == 1, f"the ruleset holds {len(rules)} rules of type {rule_type}"
    rule = rules[0]
    assert isinstance(rule, dict)
    return rule


def conditions(rule: dict[str, Any], name: str) -> set[str]:
    """Return the conditions under `name`, without the spaces Mergify allows around `=`."""
    return {str(condition).replace(" ", "") for condition in rule[name]}


def test_a_pull_request_enters_the_queue_only_with_the_label_and_green_checks(
    queue_rule: dict[str, Any],
) -> None:
    # The label is added by a person who has read the pull request (ADR-0093).
    assert conditions(queue_rule, "queue_conditions") == {
        "base=main",
        "label=queue",
        *(f"check-success={check}" for check in REQUIRED_CHECKS),
        f"check-success={CODE_SCANNING_CHECK}",
    }


def test_the_label_is_what_sends_a_pull_request_to_the_queue(
    queue_configuration: dict[str, Any],
) -> None:
    settings = queue_configuration["merge_protections_settings"]

    assert conditions(settings, "auto_merge_conditions") == {"label=queue"}


def test_the_queue_merges_only_when_the_combined_code_passes(
    queue_rule: dict[str, Any],
) -> None:
    # On the queue's draft the title is Mergify's own, so the text check is not asked again. The
    # end-to-end suite runs there and nowhere before, so it is asked there and not at entry.
    assert conditions(queue_rule, "merge_conditions") == {
        "check-success=checks",
        "check-success=end-to-end",
        "-check-skipped=end-to-end",
    }
    # Mergify counts a skipped check as a success, and the suite is skipped off the drafts: the
    # merge needs the suite to have run, wherever Mergify chose to test.
    assert "check-success=end-to-end" not in conditions(queue_rule, "queue_conditions")


def test_the_queue_writes_one_merge_commit_per_pull_request(
    queue_rule: dict[str, Any],
) -> None:
    assert queue_rule["merge_method"] == "merge"
    assert queue_rule["batch_size"] == 1
    # "<title> (#<number>)", then the description (ADR-0048).
    assert queue_rule["commit_message_format"] == {"title": "pr-title", "body": "pr-body"}


def test_the_queue_configuration_uses_no_key_mergify_is_removing(
    queue_configuration: dict[str, Any],
    queue_rule: dict[str, Any],
) -> None:
    assert "pull_request_rules" not in queue_configuration
    assert "allow_inplace_checks" not in queue_rule


def test_the_rulesets_are_the_files_the_tests_read(repository_root: Path) -> None:
    ruleset_files = {
        ruleset_file.name for ruleset_file in (repository_root / ".github" / "rulesets").iterdir()
    }

    # The third is read by `test_codeql_workflow.py`.
    assert ruleset_files == {
        "main-history.json",
        "main-pull-requests.json",
        "main-code-scanning.json",
    }


@pytest.mark.parametrize(
    "file_name", ["main-history.json", "main-pull-requests.json", "main-code-scanning.json"]
)
def test_a_ruleset_applies_to_the_default_branch_and_is_enforced(
    repository_root: Path, file_name: str
) -> None:
    ruleset = read_ruleset(repository_root, file_name)

    assert ruleset["target"] == "branch"
    assert ruleset["enforcement"] == "active"
    assert ruleset["conditions"] == DEFAULT_BRANCH_ONLY


def test_nobody_may_delete_or_force_push_main(history_ruleset: dict[str, Any]) -> None:
    assert {rule["type"] for rule in history_ruleset["rules"]} == {"deletion", "non_fast_forward"}
    # Not even the queue: it merges, and needs neither.
    assert history_ruleset["bypass_actors"] == []


def test_main_changes_through_a_pull_request_merged_with_a_merge_commit(
    pull_request_ruleset: dict[str, Any],
) -> None:
    parameters = rule_of_type(pull_request_ruleset, "pull_request")["parameters"]

    assert parameters["allowed_merge_methods"] == ["merge"]
    # Where agents push with one person's account, every pull request has that author,
    # who cannot approve it: a required approval could never be given (ADR-0093).
    assert parameters["required_approving_review_count"] == 0


def test_the_checks_are_required_from_github_actions_only(
    pull_request_ruleset: dict[str, Any],
) -> None:
    parameters = rule_of_type(pull_request_ruleset, "required_status_checks")["parameters"]

    # A check of the same name sent by another application could pass in its place.
    assert {
        (check["context"], check["integration_id"])
        for check in parameters["required_status_checks"]
    } == {(check, GITHUB_ACTIONS_APPLICATION) for check in REQUIRED_CHECKS}
    # The queue tests the combination; an up-to-date branch would serialize every merge.
    assert parameters["strict_required_status_checks_policy"] is False


def test_only_the_queue_is_exempt_from_the_pull_request_and_check_rules(
    pull_request_ruleset: dict[str, Any],
) -> None:
    assert {rule["type"] for rule in pull_request_ruleset["rules"]} == {
        "pull_request",
        "required_status_checks",
    }
    assert pull_request_ruleset["bypass_actors"] == [
        {"actor_id": MERGIFY_APPLICATION, "actor_type": "Integration", "bypass_mode": "exempt"}
    ]


def test_every_required_check_is_a_job_of_a_workflow(repository_root: Path) -> None:
    job_names = {
        str(job.get("name", job_id))
        for workflow_file in workflow_files(repository_root)
        for job_id, job in read_workflow(workflow_file)["jobs"].items()
    }

    assert job_names >= REQUIRED_CHECKS


def test_the_text_check_passes_on_the_drafts_of_the_queue_and_only_there(
    repository_root: Path,
) -> None:
    workflow = read_workflow(repository_root / ".github" / "workflows" / "pr-checks.yml")
    text_check = workflow["jobs"]["pr-text"]

    # A skipped required check counts as passed, and anyone can name a branch like the
    # queue's: the job always runs, and its steps are skipped only on a draft opened by
    # Mergify's account from this repository.
    assert "if" not in text_check
    assert text_check["env"]["QUEUE_DRAFT"] == (
        "${{ startsWith(github.head_ref, 'mergify/merge-queue/')"
        " && github.event.pull_request.user.login == 'mergify[bot]'"
        " && github.event.pull_request.head.repo.full_name == github.repository }}"
    )
    conditions_of_the_steps = [str(step.get("if", "")) for step in text_check["steps"]]
    assert conditions_of_the_steps
    assert all("env.QUEUE_DRAFT != 'true'" in condition for condition in conditions_of_the_steps)
