"""The decisions of `repo:configure` and `repo:check` (ADR-0210).

They are pure: the settings found on GitHub and the repository's ruleset files give the calls
to make, the differences and the refusals. Nothing here calls GitHub.
"""

import copy
from pathlib import Path

import pytest

from repo_checks import repo_settings
from repo_checks.repo_settings import (
    MERGE_SETTINGS,
    RepositoryState,
    Ruleset,
    differences,
    load_rulesets,
    matches,
    plan,
    refusal,
    refused_in_ci,
)

REPOSITORY = "owner/project"
MERGIFY = 10562


@pytest.fixture
def rulesets(repository_root: Path) -> list[Ruleset]:
    return load_rulesets(repository_root)


def as_github_holds(ruleset: Ruleset, identifier: int) -> dict[str, object]:
    """The file's ruleset, with the fields GitHub adds."""
    held = copy.deepcopy(ruleset.body)
    held.update({"id": identifier, "source_type": "Repository", "node_id": "RRS_x"})
    held["rules"] = [{**rule, "id": 7} for rule in held["rules"]]
    return held


def agreeing_state(rulesets: list[Ruleset]) -> RepositoryState:
    return RepositoryState(
        settings={**MERGE_SETTINGS, "private": False},
        has_queue_label=True,
        code_scanning_default_setup="not-configured",
        rulesets={
            ruleset.name: as_github_holds(ruleset, 100 + index)
            for index, ruleset in enumerate(rulesets)
        },
        installed_applications=frozenset({MERGIFY}),
        analyzed_by=frozenset({"CodeQL"}),
    )


def bare_state(**changes: object) -> RepositoryState:
    """A new repository: nothing set, nothing installed, nothing analyzed."""
    fields: dict[str, object] = {
        "settings": {
            name: not wanted if isinstance(wanted, bool) else "x"
            for name, wanted in MERGE_SETTINGS.items()
        },
        "has_queue_label": False,
        "code_scanning_default_setup": "configured",
        "rulesets": {},
        "installed_applications": frozenset(),
        "analyzed_by": frozenset(),
    }
    return RepositoryState(**{**fields, **changes})  # type: ignore[arg-type]


def ruleset_named(rulesets: list[Ruleset], word: str) -> Ruleset:
    (found,) = [ruleset for ruleset in rulesets if word in ruleset.file_name]
    return found


def test_the_three_rulesets_are_found(rulesets: list[Ruleset]) -> None:
    assert sorted(ruleset.file_name for ruleset in rulesets) == [
        "main-code-scanning.json",
        "main-history.json",
        "main-pull-requests.json",
    ]


def test_a_repository_that_agrees_with_the_files_has_no_difference_and_no_call(
    rulesets: list[Ruleset],
) -> None:
    state = agreeing_state(rulesets)
    assert differences(state, rulesets) == []
    assert plan(state, REPOSITORY, rulesets).calls == ()
    assert plan(state, REPOSITORY, rulesets).refusals == ()


def test_each_difference_is_reported(rulesets: list[Ruleset]) -> None:
    agreeing = agreeing_state(rulesets)
    squash_allowed = RepositoryState(
        **{**agreeing.__dict__, "settings": {**agreeing.settings, "allow_squash_merge": True}}
    )
    no_label = RepositoryState(**{**agreeing.__dict__, "has_queue_label": False})
    codeql_default = RepositoryState(
        **{**agreeing.__dict__, "code_scanning_default_setup": "configured"}
    )
    found = [
        differences(squash_allowed, rulesets),
        differences(no_label, rulesets),
        differences(codeql_default, rulesets),
    ]
    assert ["allow_squash_merge" in line for line in found[0]] == [True]
    assert [("queue" in line) for line in found[1]] == [True]
    assert [("default setup" in line) for line in found[2]] == [True]


def test_a_ruleset_changed_on_github_is_a_difference_and_is_updated(
    rulesets: list[Ruleset],
) -> None:
    state = agreeing_state(rulesets)
    pull_requests = ruleset_named(rulesets, "pull-requests")
    changed = copy.deepcopy(state.rulesets[pull_requests.name])
    changed["enforcement"] = "disabled"
    state = RepositoryState(
        **{**state.__dict__, "rulesets": {**state.rulesets, pull_requests.name: changed}}
    )

    assert [pull_requests.name in line for line in differences(state, rulesets)] == [True]
    (call,) = plan(state, REPOSITORY, rulesets).calls
    assert (call.method, call.path) == ("PUT", f"repos/{REPOSITORY}/rulesets/{changed['id']}")
    assert call.body == pull_requests.body


def test_a_required_check_removed_on_github_is_a_difference(rulesets: list[Ruleset]) -> None:
    state = agreeing_state(rulesets)
    pull_requests = ruleset_named(rulesets, "pull-requests")
    changed = copy.deepcopy(state.rulesets[pull_requests.name])
    for rule in changed["rules"]:
        if rule["type"] == "required_status_checks":
            rule["parameters"]["required_status_checks"].pop()
    state = RepositoryState(
        **{**state.__dict__, "rulesets": {**state.rulesets, pull_requests.name: changed}}
    )
    assert len(differences(state, rulesets)) == 1


def test_a_ruleset_on_github_that_no_file_holds_is_a_difference_and_is_left_alone(
    rulesets: list[Ruleset],
) -> None:
    state = agreeing_state(rulesets)
    state = RepositoryState(
        **{
            **state.__dict__,
            "rulesets": {**state.rulesets, "someone's rule": {"id": 5, "name": "someone's rule"}},
        }
    )
    assert any("someone's rule" in line for line in differences(state, rulesets))
    assert plan(state, REPOSITORY, rulesets).calls == ()


def test_a_new_repository_gets_every_call_that_may_be_made_now(rulesets: list[Ruleset]) -> None:
    result = plan(bare_state(), REPOSITORY, rulesets)
    assert [(call.method, call.path) for call in result.calls] == [
        ("PATCH", f"repos/{REPOSITORY}"),
        ("POST", f"repos/{REPOSITORY}/labels"),
        ("PATCH", f"repos/{REPOSITORY}/code-scanning/default-setup"),
        ("POST", f"repos/{REPOSITORY}/rulesets"),
    ]
    assert result.calls[0].body == dict(MERGE_SETTINGS)
    assert result.calls[1].body is not None
    assert result.calls[1].body["name"] == "queue"
    assert result.calls[2].body == {"state": "not-configured"}
    assert result.calls[3].body == ruleset_named(rulesets, "history").body


def test_the_pull_request_ruleset_is_refused_before_mergify_is_installed(
    rulesets: list[Ruleset],
) -> None:
    pull_requests = ruleset_named(rulesets, "pull-requests")
    reason = refusal(bare_state(), pull_requests)
    assert reason is not None
    assert str(MERGIFY) in reason
    assert "Mergify" in reason
    assert refusal(bare_state(installed_applications=frozenset({MERGIFY})), pull_requests) is None


def test_the_code_scanning_ruleset_is_refused_before_main_has_an_analysis(
    rulesets: list[Ruleset],
) -> None:
    code_scanning = ruleset_named(rulesets, "code-scanning")
    reason = refusal(bare_state(), code_scanning)
    assert reason is not None
    assert "CodeQL" in reason
    assert refusal(bare_state(analyzed_by=frozenset({"Other tool"})), code_scanning) is not None
    assert refusal(bare_state(analyzed_by=frozenset({"CodeQL"})), code_scanning) is None


def test_the_history_ruleset_is_never_refused(rulesets: list[Ruleset]) -> None:
    assert refusal(bare_state(), ruleset_named(rulesets, "history")) is None


def test_a_refused_ruleset_makes_no_call_and_is_named_in_the_plan(rulesets: list[Ruleset]) -> None:
    result = plan(bare_state(), REPOSITORY, rulesets)
    sent = [
        call.body["name"] for call in result.calls if call.path.endswith("/rulesets") and call.body
    ]
    assert sent == [ruleset_named(rulesets, "history").name]
    assert len(result.refusals) == 2


def test_a_refused_ruleset_already_on_github_is_not_touched(rulesets: list[Ruleset]) -> None:
    pull_requests = ruleset_named(rulesets, "pull-requests")
    state = bare_state(
        rulesets={
            pull_requests.name: {"id": 9, "name": pull_requests.name, "enforcement": "disabled"}
        },
    )
    result = plan(state, REPOSITORY, rulesets)
    assert not any(call.path == f"repos/{REPOSITORY}/rulesets/9" for call in result.calls)


def test_after_the_calls_a_second_run_changes_nothing(rulesets: list[Ruleset]) -> None:
    ready = bare_state(
        installed_applications=frozenset({MERGIFY}), analyzed_by=frozenset({"CodeQL"})
    )
    first = plan(ready, REPOSITORY, rulesets)
    assert first.refusals == ()
    settled = agreeing_state(rulesets)
    assert plan(settled, REPOSITORY, rulesets).calls == ()


def test_matching_ignores_what_github_adds_and_nothing_else() -> None:
    assert matches({"a": 1}, {"a": 1, "id": 3})
    assert not matches({"a": 1}, {"b": 1})
    assert not matches({"a": 1}, {"a": 2})
    assert not matches({"a": True}, {"a": 1})
    assert matches([{"t": 1}, {"t": 2}], [{"t": 2, "x": 0}, {"t": 1}])
    assert not matches([{"t": 1}], [{"t": 1}, {"t": 2}])
    assert not matches([{"t": 1}, {"t": 1}], [{"t": 1}, {"t": 2}])


def test_the_tasks_never_run_in_ci() -> None:
    assert refused_in_ci({"CI": "true"})
    assert refused_in_ci({"GITHUB_ACTIONS": "true"})
    assert not refused_in_ci({})


def test_main_refuses_in_ci_before_calling_anything(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*_: object) -> None:
        raise AssertionError("GitHub must not be called")

    monkeypatch.setattr(repo_settings, "repository_name", fail)
    monkeypatch.setattr(repo_settings, "read_state", fail)
    assert repo_settings.main(["configure"], {"CI": "true"}) == 2
    assert "never run it in CI" in capsys.readouterr().err


def test_main_refuses_an_unknown_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert repo_settings.main(["delete"], {}) == 2
    assert "usage" in capsys.readouterr().err


def test_check_exits_with_one_on_a_difference_and_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], repository_root: Path
) -> None:
    sent: list[repo_settings.Call] = []
    monkeypatch.chdir(repository_root)
    monkeypatch.setattr(repo_settings, "repository_name", lambda: REPOSITORY)
    monkeypatch.setattr(repo_settings, "read_state", lambda _: bare_state())
    monkeypatch.setattr(repo_settings, "send", sent.append)
    assert repo_settings.main(["check"], {}) == 1
    assert sent == []
    assert "difference: " in capsys.readouterr().out


def test_check_exits_with_zero_when_nothing_differs(
    monkeypatch: pytest.MonkeyPatch, repository_root: Path, rulesets: list[Ruleset]
) -> None:
    monkeypatch.chdir(repository_root)
    monkeypatch.setattr(repo_settings, "repository_name", lambda: REPOSITORY)
    monkeypatch.setattr(repo_settings, "read_state", lambda _: agreeing_state(rulesets))
    assert repo_settings.main(["check"], {}) == 0


def test_configure_sends_the_calls_in_order_and_exits_with_one_when_something_is_refused(
    monkeypatch: pytest.MonkeyPatch, repository_root: Path
) -> None:
    sent: list[repo_settings.Call] = []
    monkeypatch.chdir(repository_root)
    monkeypatch.setattr(repo_settings, "repository_name", lambda: REPOSITORY)
    monkeypatch.setattr(repo_settings, "read_state", lambda _: bare_state())
    monkeypatch.setattr(repo_settings, "send", sent.append)
    assert repo_settings.main(["configure"], {}) == 1
    assert [call.method for call in sent] == ["PATCH", "POST", "PATCH", "POST"]


def test_a_dry_run_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, repository_root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sent: list[repo_settings.Call] = []
    monkeypatch.chdir(repository_root)
    monkeypatch.setattr(repo_settings, "repository_name", lambda: REPOSITORY)
    monkeypatch.setattr(repo_settings, "read_state", lambda _: bare_state())
    monkeypatch.setattr(repo_settings, "send", sent.append)
    repo_settings.main(["configure", "--dry-run"], {})
    assert sent == []
    assert "would create the label" in capsys.readouterr().out


def test_a_ruleset_already_as_the_file_says_is_not_refused_when_applications_are_unknown(
    rulesets: list[Ruleset],
) -> None:
    state = agreeing_state(rulesets)
    unknown = RepositoryState(
        **{**state.__dict__, "installed_applications": frozenset(), "analyzed_by": frozenset()}
    )
    result = plan(unknown, REPOSITORY, rulesets)
    assert result.calls == ()
    assert result.refusals == ()


def test_with_everything_in_place_the_plan_creates_the_three_rulesets(
    rulesets: list[Ruleset],
) -> None:
    ready = bare_state(
        installed_applications=frozenset({MERGIFY}), analyzed_by=frozenset({"CodeQL"})
    )
    created = [
        call
        for call in plan(ready, REPOSITORY, rulesets).calls
        if call.method == "POST" and call.path.endswith("/rulesets")
    ]
    assert sorted(call.body["name"] for call in created if call.body) == sorted(
        r.name for r in rulesets
    )
