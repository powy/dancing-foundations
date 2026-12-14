# build(tooling): apply and check the repository settings with two tasks

- **Task ID:** 2026-12-14-2108Z_none_repo-configure
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 16 of 24 on build/services-and-roles, base test/end-to-end-stack
- **Feature flag:** none

## Context
The settings of a GitHub repository that files cannot hold are now applied by one task and checked by another. `mise run repo:configure` sets merge commits only with the pull request's title and description as the message, branches deleted at merge, the label `queue`, CodeQL's default setup off, and sends the three rulesets of `.github/rulesets/`. `mise run repo:check` reports any difference between GitHub and the files, changes nothing and exits with 1 on a difference. Both are an administrator's tasks, run on their machine with `gh` signed in, and refuse to run when `CI` or `GITHUB_ACTIONS` is set. The decisions are pure functions in `scripts/src/repo_checks/repo_settings.py`: the settings found on GitHub and the files give the calls to make, the differences and the refusals; reading GitHub and sending the calls are the edge. Only what differs is called, so a second run changes nothing, and nothing is ever deleted. The ruleset that exempts Mergify is refused until that application is installed on the repository, and the code scanning ruleset until the default branch has a CodeQL analysis (ADR-0093, ADR-0095); the other settings are still applied and the exit code is 1. ADR-0102 (proposed) records the choices, and `docs/starting-a-project.md` shrinks to the three manual installations followed by the task.

## Decisions made during the work
- To confirm: the tasks are a Python module of `scripts/` calling the `gh` command, which is not pinned in `mise.toml` (the starting guide already assumed it).
  - Why: same tooling and tests as the other checks, pure decisions, and the administrator's own sign-in. Alternatives: a shell script (cannot be unit tested), Terraform or a settings application (a new tool or an application with write access for six settings). Recorded in ADR-0102, proposed.
- To confirm: a ruleset on GitHub that no file holds is reported by `repo:check` and left alone by `repo:configure`, and an existing label is not recolored.
  - Why: the cautious choice, nothing is deleted or overwritten beyond what the files state. If wrong: add a deletion, which is one more call in the plan.
- To confirm: a ruleset is compared field by field and fields GitHub adds are ignored, so a file that omits a field cannot detect a change to it on GitHub.
  - Alternative: compare everything and report GitHub's defaults as differences, which would make `repo:check` fail on a fresh run.
- To confirm: the Actions setting that requires approval for all outside contributors stays a manual step in the guide, with the installations of Mergify and Renovate.
  - Why: it is not in the list of settings the task was asked to cover, and its API route could not be tried from here.
- To confirm: the installed applications are read from the signed-in account's installations (`user/installations`), matching the application identifier a ruleset exempts. An account that cannot list them gets a refusal, never a wrong send.
- To confirm: `repo:configure` applies what it may and exits with 1 when it refuses a ruleset, rather than doing nothing; running it again after the condition holds sends the ruleset.
- To confirm: the numbers of the record. ADR-0102 is the next free number in this stack; the index line says the next free is 0103.

## Open points
- Nothing here was run against GitHub: the real run, the check after it and the check with a deliberate difference are under "How to check". GitHub's exact answers (the `user/installations` shape, the defaults it adds to a ruleset, the `default-setup` route) are read from its documentation and not yet seen.
- `gh` must be signed in with a token that can administer the repository and read the user's installations.

## How to check
From a fresh checkout of the branch, with no GitHub access:
- `mise run test:unit` runs the new tests (`scripts/tests/test_repo_settings.py`); `mise run lint` and `mise run typecheck` pass.
- `CI=true mise run repo:check` prints "Refused: this task needs an administrator's rights; never run it in CI." and fails.

To verify on GitHub (as an administrator, `gh auth status` signed in, from the repository's checkout):
- `mise run repo:check` before anything: it lists the differences of a repository set by hand with the old guide, or none if it is the repository already configured by hand.
- `mise run repo:configure -- --dry-run` lists the calls without making them; then `mise run repo:configure`; then `mise run repo:check` prints "GitHub's settings agree with the files." and exits with 0, and a second `mise run repo:configure` prints "Nothing to change.".
- A deliberate difference: in the repository's settings on GitHub, allow squash merging (or disable the ruleset `main: pull requests and checks`), then `mise run repo:check` names it and exits with 1, and `mise run repo:configure` puts it back.
- The refusals, on a throwaway repository made from the template: `mise run repo:configure` before installing Mergify applies the settings and the history ruleset, refuses the pull request ruleset and the code scanning ruleset with their reasons, and exits with 1; after installing Mergify and one CodeQL run on `main`, the second run sends both.

## Verification
- `mise run lint`, `mise run typecheck`: pass. `mise run test:unit`: 236 passed before the review's fixes; the 23 tests of `test_repo_settings.py` pass after them (decisions, refusals, idempotence, matching, refusal in CI, check and configure with the GitHub reads replaced).
- One review round by a correctness reviewer. Fixed: a 403 on code scanning or on the rulesets (private repositories without Code Security or on the free plan) no longer aborts the run; a ruleset already as its file says is never refused; the analysis is read on the repository's default branch; a failing list of installations gives a refusal; suspended installations do not count; a misplaced comment in `mise.toml`. Not done: tests of the `gh` edge functions with recorded GitHub answers (they are covered by the run on GitHub).
- No arbiter gate for the tests was run. Nothing was run against GitHub.
