# ADR-0095: CodeQL by a workflow of the repository, and a ruleset that blocks on its alerts

- **Status:** Accepted
- **Date:** 2026-12-09
- **Topic:** Tooling, CI/CD and license
- **Related:** completes ADR-0078 (how CodeQL runs and blocks) and ADR-0093 (a third ruleset)

## Context

ADR-0078 runs CodeQL on a public repository and makes its findings block the merge, without saying how. GitHub offers two setups, and two ways to block.

Three facts of this repository weigh on the choice:

- The merge queue (ADR-0043) is exempt from the ruleset that requires a pull request and its checks (ADR-0093): a rule placed there does not bind it.
- CodeQL's action does not fail its job when it finds something. It sends its results to GitHub's code scanning, which raises alerts; a rule of GitHub then refuses the merge.
- Every job so far holds a read-only token (ADR-0037). Sending results needs one write permission.

## Decision

**CodeQL runs from a workflow of the repository** (`.github/workflows/codeql.yml`), what GitHub calls the advanced setup.

| Option | Pros | Cons |
| --- | --- | --- |
| **A workflow of the repository (chosen)** | Analyzes every pull request, forks included; versioned and reviewed like the other checks; pinned by commit and updated by Renovate; the languages are in a file | One more workflow to maintain; one job with a write permission |
| GitHub's default setup | One setting, nothing to maintain; GitHub chooses the languages | Does not analyze pull requests from forks; reported to skip a pull request with no analyzable change, which leaves a required result missing; lives in the settings, outside the files; cannot run next to a workflow |

- It runs on every pull request with no path filter, on each push to `main`, and once a week. The run on `main` is the base a pull request's alerts are compared to; the weekly run renews it when a run on `main` failed or was lost. The queries change only with the action's version, which a pull request updates.
- Languages: `actions`, `javascript-typescript` and `python`, read without being built. Each language joins with the first folder of its code: JavaScript and TypeScript came with the frontend.
- Its job widens its permissions, as only the report of the nightly scan also does (ADR-0078): `security-events: write`, to send its results. In exchange it runs no command and no code of the repository: only the checkout and the two parts of CodeQL's action. A test holds both.

**A third ruleset blocks the merge** (`.github/rulesets/main-code-scanning.json`): GitHub's code scanning rule for the tool CodeQL, at any severity, with nobody exempt.

| Option | Pros | Cons |
| --- | --- | --- |
| **A ruleset of its own, nobody exempt (chosen)** | Binds the merge queue and a merge by hand alike; one purpose per file | A third file to send to GitHub |
| The rule in the pull request ruleset | No new file | The queue is exempt from it: a pull request sent to the queue would merge with an open alert |
| Failing the job on its own results, through the final check | Independent of GitHub's rule; needs no write permission | A false alarm could only be silenced in the code; CodeQL has no exception file with dates |

- Any alert blocks, whatever its severity: the one mode of ADR-0078.
- The rule also blocks while the results of a pull request are missing or in progress.

## Consequences

- **An outage of CodeQL or of code scanning blocks every merge, merges by hand included**: nobody is exempt, which is what ADR-0093 avoided for the pull request ruleset. The way out is an administrator's: send the ruleset with `"enforcement": "disabled"`, merge, then send the file again. It is accepted because GitHub runs both the analysis and the merge, so an outage of one rarely leaves the other usable, and because the alternative is a queue that merges past an alert.
- A broken `codeql.yml` on `main` does not lock the repository: a pull request runs its own version of the workflow, so an ordinary pull request fixes it.
- The queue waits for the check named `CodeQL`, which GitHub adds to a pull request once its results are in (`.mergify.yml`): a pull request that fails it is not queued, instead of being tested for nothing and refused at the merge. The ruleset stays what blocks, and may be stricter: the check follows its own failure threshold, a setting of GitHub, so a lesser alert can pass it, be queued and be refused at the merge.
- A false alarm is dismissed on GitHub, with a reason and by a person, and has no expiry date: CodeQL offers nothing closer to the dated exceptions of ADR-0078. Dismissed alerts are listed in the repository's Security tab.
- The ruleset is sent to GitHub only after the workflow has run once on `main`; before the first results, the rule blocks every pull request.
- A pull request waits for one job per language.
- On a private repository without GitHub Code Security, the workflow and the ruleset are removed (ADR-0078); `docs/starting-a-project.md` lists what goes with them.
- GitHub's default setup stays off: while it is on, GitHub refuses the results of a workflow.
- To confirm on GitHub: that a pull request from a fork, whose token is read-only, has its results accepted; that the rule stops the merge queue; and that the results of a pull request still count after `main` has moved, or after GitHub has retargeted a stacked pull request to `main`, since neither starts a new analysis.

**Depends on:** ADR-0037, ADR-0043, ADR-0078, ADR-0093.

## Sources

- [GitHub Docs: set code scanning merge protection](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/manage-your-configuration/set-merge-protection)
- [GitHub Docs: available rules for rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)
- [GitHub Docs: REST API for repository rules](https://docs.github.com/en/rest/repos/rules)
