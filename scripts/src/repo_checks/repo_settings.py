"""The repository settings that files cannot hold, applied and checked from the files (ADR-0210).

`configure` brings a GitHub repository to the state the repository's files describe: merge
commits only, the label `queue`, CodeQL's default setup off, and the rulesets of
`.github/rulesets/`. `check` reports any difference and changes nothing. An administrator runs
them from their machine with the `gh` command, never in CI.

The decisions are pure functions: the settings found on GitHub (`RepositoryState`) and the
files (`Ruleset`) give the calls to make (`plan`) or the differences (`differences`). Reading
GitHub and sending the calls are the edge, at the end of the module; `nightly_scan` uses the same
`pages` and `send` in CI, with its job's own token, and never `configure` or `check`.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RULESETS_FOLDER = Path(".github/rulesets")
QUEUE_LABEL = "queue"
QUEUE_LABEL_COLOR = "0e8a16"
QUEUE_LABEL_DESCRIPTION = "A person has read this pull request: the merge queue may take it"
CODE_SCANNING_RULE = "code_scanning"
# Merge commits only, titled and described by the pull request, branches deleted at merge
# (ADR-0043, ADR-0048, ADR-0093).
MERGE_SETTINGS: Mapping[str, object] = {
    "allow_merge_commit": True,
    "allow_squash_merge": False,
    "allow_rebase_merge": False,
    "merge_commit_title": "PR_TITLE",
    "merge_commit_message": "PR_BODY",
    "delete_branch_on_merge": True,
}
# Each call takes a second; a hung one must fail the task, not hold the terminal.
TIMEOUT_SECONDS = 60

JsonObject = dict[str, Any]


@dataclass(frozen=True)
class Ruleset:
    """A ruleset as the repository's file holds it."""

    file_name: str
    body: JsonObject

    @property
    def name(self) -> str:
        return str(self.body["name"])


@dataclass(frozen=True)
class RepositoryState:
    """What GitHub says about the repository, as read by `read_state`."""

    settings: Mapping[str, object]
    has_queue_label: bool
    code_scanning_default_setup: str
    # The rulesets set on the repository itself, by name, with their rules.
    rulesets: Mapping[str, JsonObject]
    # The identifiers of the GitHub applications installed on the repository.
    installed_applications: frozenset[int]
    # The tools that have analyzed the default branch.
    analyzed_by: frozenset[str]


@dataclass(frozen=True)
class Call:
    """One request to GitHub's API."""

    description: str
    method: str
    path: str
    body: JsonObject | None = None


@dataclass(frozen=True)
class Plan:
    calls: tuple[Call, ...]
    refusals: tuple[str, ...]


def matches(wanted: object, found: object) -> bool:
    """Whether what GitHub holds says what the file says.

    GitHub adds fields of its own (identifiers, dates, defaults), so an object matches when
    every field of the file is in GitHub's and equal; a list matches when it has the same
    length and each item of the file matches a different item of GitHub's.
    """
    if isinstance(wanted, dict):
        return isinstance(found, dict) and all(
            key in found and matches(value, found[key]) for key, value in wanted.items()
        )
    if isinstance(wanted, list):
        return isinstance(found, list) and len(wanted) == len(found) and _pairs(wanted, found)
    return wanted == found and type(wanted) is type(found)


def _pairs(wanted: list[object], found: list[object]) -> bool:
    if not wanted:
        return True
    first, *others = wanted
    return any(
        matches(first, candidate) and _pairs(others, found[:index] + found[index + 1 :])
        for index, candidate in enumerate(found)
    )


def setting_differences(state: RepositoryState) -> list[str]:
    return [
        f"repository setting {name}: GitHub has {state.settings.get(name)!r}, the files want {wanted!r}"
        for name, wanted in MERGE_SETTINGS.items()
        if state.settings.get(name) != wanted
    ]


def ruleset_differences(state: RepositoryState, rulesets: Sequence[Ruleset]) -> list[str]:
    missing_or_changed = [
        f"ruleset {ruleset.name!r}: not set on GitHub"
        if ruleset.name not in state.rulesets
        else f"ruleset {ruleset.name!r}: GitHub's differs from {RULESETS_FOLDER / ruleset.file_name}"
        for ruleset in rulesets
        if not (
            ruleset.name in state.rulesets and matches(ruleset.body, state.rulesets[ruleset.name])
        )
    ]
    wanted_names = {ruleset.name for ruleset in rulesets}
    unknown = [
        f"ruleset {name!r}: set on GitHub, in no file"
        for name in sorted(state.rulesets.keys() - wanted_names)
    ]
    return [*missing_or_changed, *unknown]


def differences(state: RepositoryState, rulesets: Sequence[Ruleset]) -> list[str]:
    """Every difference between GitHub's settings and the files; empty when they agree."""
    return [
        *setting_differences(state),
        *([] if state.has_queue_label else [f"label {QUEUE_LABEL!r}: missing"]),
        *(
            []
            if state.code_scanning_default_setup == "not-configured"
            else [
                "CodeQL default setup: "
                f"{state.code_scanning_default_setup!r}, it must be off (ADR-0095)"
            ]
        ),
        *ruleset_differences(state, rulesets),
    ]


def refusal(state: RepositoryState, ruleset: Ruleset) -> str | None:
    """Why this ruleset must not be sent yet, or None when it may.

    A ruleset that exempts an application is refused while the application is not installed
    (the exemption would name nobody, and the rule would bind the queue); one that blocks on
    a code scanning tool is refused while the default branch has no analysis by that tool (the
    rule would block every pull request, ADR-0095).
    """
    exempt = [
        actor["actor_id"]
        for actor in ruleset.body.get("bypass_actors", [])
        if actor.get("actor_type") == "Integration"
    ]
    not_installed = sorted(set(exempt) - state.installed_applications)
    tools = [
        tool["tool"]
        for rule in ruleset.body.get("rules", [])
        if rule.get("type") == CODE_SCANNING_RULE
        for tool in rule.get("parameters", {}).get("code_scanning_tools", [])
    ]
    not_analyzed = sorted(set(tools) - state.analyzed_by)
    reasons = [
        *(
            f"the application {identifier} that it exempts is not installed on the repository"
            f" (install Mergify first)"
            for identifier in not_installed
        ),
        *(
            f"{tool} has no analysis of the default branch yet: let its workflow run on the"
            f" default branch first"
            for tool in not_analyzed
        ),
    ]
    if not reasons:
        return None
    return f"ruleset {ruleset.name!r} is not sent: " + "; ".join(reasons)


def ruleset_call(state: RepositoryState, repository: str, ruleset: Ruleset) -> Call | None:
    found = state.rulesets.get(ruleset.name)
    if found is None:
        return Call(
            f"create the ruleset {ruleset.name!r}",
            "POST",
            f"repos/{repository}/rulesets",
            ruleset.body,
        )
    if matches(ruleset.body, found):
        return None
    return Call(
        f"update the ruleset {ruleset.name!r}",
        "PUT",
        f"repos/{repository}/rulesets/{found['id']}",
        ruleset.body,
    )


def plan(state: RepositoryState, repository: str, rulesets: Sequence[Ruleset]) -> Plan:
    """The calls that bring GitHub to the state of the files, and what is refused for now.

    Only what differs is called, so a second run changes nothing. A ruleset is sent after the
    settings, and a refused one is left as it is (never deleted, never loosened).
    """
    # Only a ruleset that would be sent can be refused: one already as the file says is fine.
    refusals = {
        ruleset.name: refusal(state, ruleset)
        if ruleset_call(state, repository, ruleset) is not None
        else None
        for ruleset in rulesets
    }
    return Plan(
        calls=(
            *(
                [
                    Call(
                        "set merge commits only, branches deleted at merge",
                        "PATCH",
                        f"repos/{repository}",
                        dict(MERGE_SETTINGS),
                    )
                ]
                if setting_differences(state)
                else []
            ),
            *(
                []
                if state.has_queue_label
                else [
                    Call(
                        f"create the label {QUEUE_LABEL!r}",
                        "POST",
                        f"repos/{repository}/labels",
                        {
                            "name": QUEUE_LABEL,
                            "color": QUEUE_LABEL_COLOR,
                            "description": QUEUE_LABEL_DESCRIPTION,
                        },
                    )
                ]
            ),
            *(
                []
                if state.code_scanning_default_setup == "not-configured"
                else [
                    Call(
                        "turn CodeQL's default setup off",
                        "PATCH",
                        f"repos/{repository}/code-scanning/default-setup",
                        {"state": "not-configured"},
                    )
                ]
            ),
            *(
                call
                for ruleset in rulesets
                if refusals[ruleset.name] is None
                and (call := ruleset_call(state, repository, ruleset)) is not None
            ),
        ),
        refusals=tuple(reason for reason in refusals.values() if reason is not None),
    )


def refused_in_ci(environment: Mapping[str, str]) -> bool:
    """These tasks hold an administrator's rights: they never run in CI."""
    return bool(environment.get("CI") or environment.get("GITHUB_ACTIONS"))


def load_rulesets(root: Path) -> list[Ruleset]:
    folder = root / RULESETS_FOLDER
    return [
        Ruleset(path.name, json.loads(path.read_text(encoding="utf-8")))
        for path in sorted(folder.glob("*.json"))
    ]


# Edge: `gh`, GitHub's command line client, signed in by an administrator (by the job's
# token for `nightly_scan`). Reading never
# changes anything; the calls of a plan are the only writes.

Gh = Callable[[Sequence[str], JsonObject | None], Any]


def gh_api(arguments: Sequence[str], body: JsonObject | None) -> Any:
    """Run `gh api`; return the JSON it prints (None for an empty answer)."""
    command = ["gh", "api", *arguments]
    if body is not None:
        command += ["--input", "-"]
    done = subprocess.run(  # noqa: S603
        command,  # noqa: S607
        input=json.dumps(body) if body is not None else None,
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if done.returncode != 0:
        raise RuntimeError(f"`{' '.join(command)}` failed:\n{done.stdout}{done.stderr}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def gh_status(arguments: Sequence[str]) -> tuple[bool, Any]:
    """Run a read that may answer 404 (nothing there yet) or 403 (the feature is not available
    to this repository, e.g. code scanning without GitHub Code Security): (found, JSON)."""
    done = subprocess.run(  # noqa: S603
        ["gh", "api", *arguments],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if done.returncode == 0:
        return True, json.loads(done.stdout) if done.stdout.strip() else None
    if any(f"HTTP {code}" in done.stderr + done.stdout for code in (403, 404)):
        return False, None
    raise RuntimeError(f"`gh api {' '.join(arguments)}` failed:\n{done.stdout}{done.stderr}")


def pages(arguments: Sequence[str], field: str | None) -> list[Any]:
    """Every item of a paginated list (`field` names the list inside each page, if any)."""
    done = subprocess.run(  # noqa: S603
        ["gh", "api", "--paginate", "--slurp", *arguments],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if done.returncode != 0:
        raise RuntimeError(f"`gh api {' '.join(arguments)}` failed:\n{done.stdout}{done.stderr}")
    return [
        item
        for page in json.loads(done.stdout)
        for item in (page[field] if field is not None else page)
    ]


def repository_name() -> str:
    done = subprocess.run(  # noqa: S603
        ["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    if done.returncode != 0 or "/" not in done.stdout:
        raise RuntimeError(f"The repository is unknown to `gh`:\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


def installed_applications(repository: str) -> frozenset[int]:
    """The applications installed on the repository, among the installations of the signed-in
    account (`gh`'s own token is a user token, which can list them)."""
    owner = repository.split("/")[0]
    identifiers: set[int] = set()
    try:
        installations = pages(["user/installations"], "installations")
    except RuntimeError:
        # The token cannot list them: nothing is known to be installed, so a ruleset that
        # needs an application is refused rather than sent.
        return frozenset()
    for installation in installations:
        if installation.get("suspended_at"):
            continue
        if installation["account"]["login"].lower() != owner.lower():
            continue
        if installation["repository_selection"] == "all":
            identifiers.add(int(installation["app_id"]))
            continue
        selected = pages([f"user/installations/{installation['id']}/repositories"], "repositories")
        if any(item["full_name"].lower() == repository.lower() for item in selected):
            identifiers.add(int(installation["app_id"]))
    return frozenset(identifiers)


def analysis_tools(repository: str, branch: str) -> frozenset[str]:
    found, analyses = gh_status(
        [f"repos/{repository}/code-scanning/analyses?per_page=100&ref=refs/heads/{branch}"]
    )
    return (
        frozenset(item["tool"]["name"] for item in analyses) if found and analyses else frozenset()
    )


def read_state(repository: str) -> RepositoryState:
    settings = gh_api([f"repos/{repository}"], None)
    label_found, _ = gh_status([f"repos/{repository}/labels/{QUEUE_LABEL}"])
    _, default_setup = gh_status([f"repos/{repository}/code-scanning/default-setup"])
    rulesets_available, _ = gh_status([f"repos/{repository}/rulesets?per_page=1"])
    listed = (
        pages([f"repos/{repository}/rulesets?includes_parents=false"], None)
        if rulesets_available
        else []
    )
    rulesets = {
        item["name"]: gh_api([f"repos/{repository}/rulesets/{item['id']}"], None)
        for item in listed
        if item.get("source_type", "Repository") == "Repository"
    }
    return RepositoryState(
        settings=settings,
        has_queue_label=label_found,
        code_scanning_default_setup=(default_setup or {}).get("state", "not-configured"),
        rulesets=rulesets,
        installed_applications=installed_applications(repository),
        analyzed_by=analysis_tools(repository, settings["default_branch"]),
    )


def send(call: Call) -> None:
    method_and_path = ["--method", call.method, call.path]
    gh_api(method_and_path, call.body)


USAGE = "usage: python -m repo_checks.repo_settings configure [--dry-run] | check\n"


def main(arguments: list[str], environment: Mapping[str, str]) -> int:
    if arguments not in (["configure"], ["configure", "--dry-run"], ["check"]):
        sys.stderr.write(USAGE)
        return 2
    if refused_in_ci(environment):
        sys.stderr.write(
            "Refused: this task needs an administrator's rights; never run it in CI.\n"
        )
        return 2
    rulesets = load_rulesets(Path.cwd())
    repository = repository_name()
    sys.stdout.write(f"Repository: {repository}\n")
    state = read_state(repository)
    if arguments == ["check"]:
        found = differences(state, rulesets)
        for line in found:
            sys.stdout.write(f"difference: {line}\n")
        if found:
            sys.stdout.write("Run `mise run repo:configure` to bring GitHub to the files.\n")
            return 1
        sys.stdout.write("GitHub's settings agree with the files.\n")
        return 0
    to_do = plan(state, repository, rulesets)
    dry = "--dry-run" in arguments
    for call in to_do.calls:
        sys.stdout.write(f"{'would ' if dry else ''}{call.description}\n")
        if not dry:
            send(call)
    if not to_do.calls:
        sys.stdout.write("Nothing to change.\n")
    for reason in to_do.refusals:
        sys.stdout.write(f"refused: {reason}\n")
    return 1 if to_do.refusals else 0


if __name__ == "__main__":
    # The one read of the environment: the entry point of a repository task, not the application.
    sys.exit(main(sys.argv[1:], dict(os.environ)))  # noqa: TID251
