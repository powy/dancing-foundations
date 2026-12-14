# ADR-0102: The repository settings are applied and checked by two tasks

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Tooling, CI/CD and license
- **Related:** applies ADR-0093 (rulesets, label) and ADR-0095 (code scanning ruleset, CodeQL's default setup off); uses ADR-0043 (merge commits only) and ADR-0048 (merge message)

## Context

The rules of `main` live in files (`.github/rulesets/`), but sending them is a manual command, and four more settings live only in GitHub's interface: merge commits only with the pull request's title and description as the message, branches deleted at merge, the label `queue`, and CodeQL's default setup off. Each project started from this foundation needs the same steps (`docs/starting-a-project.md`), and an administrator can change any of them on GitHub without touching a file (ADR-0093).

Two orders matter. The ruleset that exempts the merge queue names the Mergify application: sent before the application is installed, it exempts nobody, and the queue cannot merge. The ruleset that blocks on code scanning alerts, sent before the default branch has an analysis, blocks every pull request (ADR-0095).

## Decision

**Two mise tasks bring a GitHub repository to the state of the files, and report when it is not there.** `mise run repo:configure` applies, `mise run repo:check` only reports and exits with 1 on any difference.

| Option | Pros | Cons |
| --- | --- | --- |
| **A Python module of `scripts/`, calling `gh` (chosen)** | Same tooling and tests as the other checks; decisions are pure functions testable offline; `gh` carries the administrator's own sign-in | Needs `gh` installed and signed in on the administrator's machine |
| A shell script of `gh` commands | Shortest | Cannot be unit tested; no comparison logic |
| Terraform or a settings application (Probot settings) | Declarative, drift detection | A new tool and a state or an application with write access to every repository, for six settings |
| Steps in a guide (as before) | Nothing to build | Forgotten steps, silent drift |

- **What it sets:** the merge settings of the repository, the label `queue`, CodeQL's default setup off, and each file of `.github/rulesets/`, identified by its `name`.
- **Safely re-runnable.** Only what differs is called: a second run changes nothing. A ruleset on GitHub is compared with its file field by field; fields GitHub adds (identifiers, dates, defaults) are ignored.
- **Never destructive.** It creates and updates; it deletes nothing. A ruleset on GitHub that no file holds is reported by `repo:check` and left alone. An existing label is not recolored.
- **Order refusals.** A ruleset that exempts an application is not sent while that application is not installed on the repository; one that blocks on a code scanning tool is not sent while the default branch has no analysis by that tool. The other settings are still applied, the refusals are listed, and the exit code is 1; running the task again once the condition holds sends the ruleset. Installing Mergify stays manual.
- **An administrator's task, never CI.** It needs administration rights, which no workflow holds (ADR-0037). It refuses to run when `CI` or `GITHUB_ACTIONS` is set. `gh` is the administrator's own tool, as `docs/starting-a-project.md` already assumed; it is not pinned in `mise.toml`.
- **Not covered:** installing the Mergify and Renovate applications, and the Actions setting that requires an approval for all outside contributors; both stay in `docs/starting-a-project.md`.

## Consequences

- A new project runs one task instead of seven steps, after installing Mergify.
- `repo:check` is the way to notice drift of the rulesets that ADR-0093 says the files do not watch. Nothing runs it automatically.
- GitHub's answer to a ruleset can hold defaults the files do not state; the comparison ignores them, so a file that omits a field cannot detect a change to that field on GitHub. A rule worth watching is written in the file.
- Detecting the installed applications relies on the signed-in account's installations list (`user/installations`): an account that cannot see them gets a refusal, never a wrong send.

**Depends on:** ADR-0035, ADR-0093, ADR-0095.

## Sources

- [GitHub Docs: REST API for repository rulesets](https://docs.github.com/en/rest/repos/rules)
- [GitHub Docs: REST API for code scanning (default setup, analyses)](https://docs.github.com/en/rest/code-scanning/code-scanning)
- [GitHub Docs: REST API for repositories (merge settings)](https://docs.github.com/en/rest/repos/repos#update-a-repository)
- [GitHub Docs: REST API for apps (installations of the signed-in user)](https://docs.github.com/en/rest/apps/installations)
