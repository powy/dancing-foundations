"""The security scans of a pull request: secrets and dependencies (ADR-0078, ADR-0092).

The secret scan reads every commit the pull request introduces, since a secret added then
removed stays in the history. The dependency scan reads every lockfile, for known
vulnerabilities and for licenses outside the accepted list (ADR-0094).
"""

import os
import shutil
import tomllib
from pathlib import Path
from typing import Any

import pytest
from temporary_repository import SCANNER_BAIT, TemporaryRepository
from workflows import read_workflow

COMMIT_SCAN = "scan:pull-request-secrets"
DEPENDENCY_SCAN = "scan:dependencies"
# What ADR-0094 accepts: permissive licenses, and MPL-2.0, whose obligations stop at
# the files of the dependency itself.
ACCEPTED_LICENSES = {
    "0BSD",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "BlueOak-1.0.0",
    "ISC",
    "MIT",
    "MIT-0",
    "MPL-2.0",
    "PSF-2.0",
    "Python-2.0",
    "Unicode-3.0",
    "Unlicense",
    "Zlib",
}
# The lockfiles of the Python, JavaScript and Rust package managers, the ecosystems in use.
LOCKFILE_NAMES = {
    "Cargo.lock",
    "uv.lock",
    "poetry.lock",
    "pdm.lock",
    "pylock.toml",
    "Pipfile.lock",
    "pnpm-lock.yaml",
    "package-lock.json",
    "yarn.lock",
    "bun.lock",
}


def is_lockfile(file_path: str) -> bool:
    name = Path(file_path).name
    return (
        name in LOCKFILE_NAMES
        or (name.startswith("requirements") and name.endswith(".txt"))
        or (name.startswith("pylock.") and name.endswith(".toml"))
    )


@pytest.fixture(scope="module")
def tasks(repository_root: Path) -> dict[str, Any]:
    configuration = tomllib.loads((repository_root / "mise.toml").read_text(encoding="utf-8"))
    declared_tasks = configuration["tasks"]
    assert isinstance(declared_tasks, dict)
    return declared_tasks


def commands_of(task: dict[str, Any]) -> list[str]:
    run = task["run"]
    return [run] if isinstance(run, str) else list(run)


class PullRequestCheckout(TemporaryRepository):
    """A repository checked out as CI does for a pull request: on the merge commit."""

    def commit(self, file_path: str, content: str | None, title: str) -> None:
        if content is None:
            (self.folder / file_path).unlink()
        else:
            self.write(file_path, content)
        self.succeed("git", "add", "--all")
        self.succeed("git", "commit", "--message", f"{title}\n\nFor the scan to read.\n")

    def switch(self, branch: str) -> None:
        self.succeed("git", "switch", branch)

    def merge_into_main(self) -> None:
        self.switch("main")
        self.succeed(
            "git", "merge", "--no-ff", "--message", "Merge the pull request", "feat/example"
        )


@pytest.fixture
def checkout(repository_root: Path, tmp_path: Path) -> PullRequestCheckout:
    folder = tmp_path / "repository"
    folder.mkdir()
    shutil.copyfile(repository_root / "mise.toml", folder / "mise.toml")
    environment = dict(os.environ) | {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_AUTHOR_NAME": "Ada Lovelace",
        "GIT_AUTHOR_EMAIL": "ada@example.org",
        "GIT_COMMITTER_NAME": "Ada Lovelace",
        "GIT_COMMITTER_EMAIL": "ada@example.org",
        "MISE_TRUSTED_CONFIG_PATHS": str(folder),
    }
    repository = PullRequestCheckout(folder, environment)
    repository.succeed("git", "init", "--initial-branch", "main")
    repository.succeed("git", "add", "--all")
    repository.succeed("git", "commit", "--message", "build: add the configuration\n\nBase.\n")
    repository.succeed("git", "switch", "--create", "feat/example")
    return repository


def test_a_pull_request_without_secret_passes(checkout: PullRequestCheckout) -> None:
    checkout.commit("notes.md", "Nothing to hide.\n", "docs: add notes")
    checkout.merge_into_main()

    outcome = checkout.run("mise", "run", COMMIT_SCAN)

    assert outcome.exit_code == 0, outcome.output


def test_a_secret_added_then_removed_in_the_pull_request_is_found_and_not_printed(
    checkout: PullRequestCheckout,
) -> None:
    checkout.commit("settings.env", f"TOKEN={SCANNER_BAIT}\n", "feat: add settings")
    checkout.commit("settings.env", None, "fix: remove the settings")
    checkout.merge_into_main()

    outcome = checkout.run("mise", "run", COMMIT_SCAN)

    assert outcome.exit_code != 0
    assert "leaks found: 1" in outcome.output
    assert SCANNER_BAIT not in outcome.output


def test_the_secret_scan_says_where_the_secret_is(checkout: PullRequestCheckout) -> None:
    # Seen on a real pull request: without it, the log only counted the leaks.
    checkout.commit("settings.env", f"TOKEN={SCANNER_BAIT}\n", "feat: add settings")
    checkout.merge_into_main()

    outcome = checkout.run("mise", "run", COMMIT_SCAN)

    assert "settings.env" in outcome.output
    assert "github-pat" in outcome.output
    assert SCANNER_BAIT not in outcome.output


def test_a_secret_already_in_the_base_branch_is_not_this_pull_request_s(
    checkout: PullRequestCheckout,
) -> None:
    # The older change is in the history of both sides: the branch was updated from the
    # base branch after it. Only the range keeps it out of the scan.
    checkout.switch("main")
    checkout.commit("old.env", f"TOKEN={SCANNER_BAIT}\n", "feat: an older change")
    checkout.switch("feat/example")
    checkout.succeed("git", "merge", "--no-ff", "--message", "Merge branch 'main'", "main")
    checkout.commit("notes.md", "Nothing to hide.\n", "docs: add notes")
    checkout.merge_into_main()

    outcome = checkout.run("mise", "run", COMMIT_SCAN)

    assert outcome.exit_code == 0, outcome.output


def test_a_secret_typed_while_resolving_a_conflict_in_the_pull_request_is_found(
    checkout: PullRequestCheckout,
) -> None:
    # Updating a branch means merging the base branch into it (no rebase): what the merge
    # adds by hand is in no ordinary commit, and git shows no patch for a merge by default.
    checkout.commit("notes.md", "From the branch.\n", "docs: add notes")
    checkout.switch("main")
    checkout.commit("notes.md", "From the base branch.\n", "docs: add other notes")
    checkout.switch("feat/example")
    conflict = checkout.git("merge", "main")
    assert conflict.exit_code != 0, "the two branches were meant to conflict"
    checkout.commit("notes.md", f"Resolved.\nTOKEN={SCANNER_BAIT}\n", "Merge branch 'main'")
    checkout.merge_into_main()

    outcome = checkout.run("mise", "run", COMMIT_SCAN)

    assert outcome.exit_code != 0
    assert "leaks found: 1" in outcome.output


def test_the_secret_scan_fails_when_the_checkout_is_not_a_merge(
    checkout: PullRequestCheckout,
) -> None:
    # Without the pull request's commits there is nothing to read: the scan must not pass.
    checkout.commit("notes.md", "Nothing to hide.\n", "docs: add notes")

    outcome = checkout.run("mise", "run", COMMIT_SCAN)

    assert outcome.exit_code != 0
    # The scanner ends every scan with "leaks found" or "no leaks found": it never started.
    assert "leaks found" not in outcome.output
    checkout.merge_into_main()
    assert checkout.run("mise", "run", COMMIT_SCAN).exit_code == 0


def test_an_inline_allow_comment_does_not_hide_a_secret_from_the_scan(
    tasks: dict[str, Any],
) -> None:
    assert any("--ignore-gitleaks-allow" in command for command in commands_of(tasks[COMMIT_SCAN]))


def test_the_secret_scan_never_asks_a_live_service(tasks: dict[str, Any]) -> None:
    # A scanner that sends what it finds to the network is a leak of its own (ADR-0092).
    assert all("--validation" not in command for command in commands_of(tasks[COMMIT_SCAN]))


def dependency_scan_command(tasks: dict[str, Any]) -> str:
    scanner_commands = [
        command for command in commands_of(tasks[DEPENDENCY_SCAN]) if "osv-scanner" in command
    ]
    assert len(scanner_commands) == 1
    return scanner_commands[0]


def test_the_dependency_scan_reads_every_lockfile_of_the_repository(
    repository_root: Path, tasks: dict[str, Any]
) -> None:
    repository = TemporaryRepository(repository_root, dict(os.environ))
    tracked_files = repository.succeed("git", "ls-files").splitlines()
    lockfiles = {path for path in tracked_files if is_lockfile(path)}
    command = dependency_scan_command(tasks)

    named = {word.removeprefix("--lockfile=") for word in command.split() if "--lockfile" in word}
    # The task leaves these two out once a project has deleted the FastAPI backend (CTR-R34).
    if not (repository_root / "backend/pyproject.toml").is_file():
        named -= {"backend/uv.lock", "packages/auth/uv.lock"}

    assert lockfiles
    assert named == lockfiles


def test_the_dependency_scan_accepts_the_decided_licenses_only(
    tasks: dict[str, Any],
) -> None:
    license_options = [
        word for word in dependency_scan_command(tasks).split() if word.startswith("--licenses")
    ]

    assert len(license_options) == 1
    assert set(license_options[0].removeprefix("--licenses=").split(",")) == ACCEPTED_LICENSES


@pytest.mark.req("RUST-R30")
def test_the_rust_dependency_check_accepts_the_same_licenses_and_holds_no_exception(
    repository_root: Path,
) -> None:
    deny_file = repository_root / "backend-rust" / "deny.toml"
    rules = tomllib.loads(deny_file.read_text(encoding="utf-8"))

    assert set(rules["licenses"]["allow"]) == ACCEPTED_LICENSES
    # An exception needs a reason and a date (ADR-0078), which `exception_dates` does not read in
    # this file: the change that brings the first one adds that check.
    assert not {"exceptions", "clarify"} & rules["licenses"].keys()
    assert rules["licenses"]["include-dev"] is True
    # Nothing is left out of the graph, and nothing optional is skipped.
    assert rules["graph"] == {"all-features": True}
    assert rules["bans"]["wildcards"] == "deny"
    assert not {"skip", "skip-tree"} & rules["bans"].keys()
    # Nothing but these two: any other key of the table widens what is accepted.
    assert rules["sources"] == {"unknown-registry": "deny", "unknown-git": "deny"}


@pytest.mark.req("RUST-R30")
def test_the_rust_dependency_check_refuses_what_an_advisory_reports(repository_root: Path) -> None:
    # Seen on the settings only: the database of the advisories comes from the network.
    deny_file = repository_root / "backend-rust" / "deny.toml"
    rules = tomllib.loads(deny_file.read_text(encoding="utf-8"))

    assert rules["advisories"] == {"unmaintained": "all", "unsound": "all", "yanked": "deny"}


def test_the_dependency_scan_uses_the_one_exception_file(tasks: dict[str, Any]) -> None:
    assert "--config=osv-scanner.toml" in dependency_scan_command(tasks).split()


@pytest.fixture(scope="module")
def security_job(repository_root: Path) -> dict[str, Any]:
    workflow = read_workflow(repository_root / ".github" / "workflows" / "ci.yml")
    job = workflow["jobs"]["security"]
    assert isinstance(job, dict)
    return job


def test_the_security_job_checks_out_every_commit_of_the_pull_request(
    security_job: dict[str, Any],
) -> None:
    checkouts = [
        step for step in security_job["steps"] if "actions/checkout" in step.get("uses", "")
    ]

    assert len(checkouts) == 1
    # Zero means the whole history: the commits of the pull request are in it.
    assert checkouts[0]["with"]["fetch-depth"] == 0
    assert checkouts[0]["with"]["persist-credentials"] is False


@pytest.mark.parametrize(
    "command",
    [
        f"mise run {COMMIT_SCAN}",
        f"mise run {DEPENDENCY_SCAN}",
        "python -m repo_checks.exception_dates .",
    ],
)
def test_the_security_job_runs_each_scan_even_when_another_failed(
    security_job: dict[str, Any], command: str
) -> None:
    steps = [step for step in security_job["steps"] if command in str(step.get("run", ""))]

    assert len(steps) == 1
    # One run shows every finding; a failed step still fails the job.
    assert steps[0]["if"] == "${{ !cancelled() }}"


def test_the_security_job_gets_no_secret_and_no_write_access(
    security_job: dict[str, Any],
) -> None:
    assert "permissions" not in security_job
    assert "secrets." not in str(security_job)
