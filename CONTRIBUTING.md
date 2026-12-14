# Contributing

The rules everyone follows in this repository, human or coding agent. They exist so the repository stays consistent: **formats are required, extra documents are not.** How you organize your own work is up to you.

**Until the tooling is built**, the CI checks, the merge queue, the `mise` commands and the files this page names that are not in the repository yet describe the target state.

## Branches

`<type>/<ticket>-<slug>`, or `<type>/<slug>` without a ticket. Types are the Conventional Commits types listed below. Branches are short-lived and start from `main`, or from their parent's branch in a stack.

```
feat/12-full-refund
fix/session-expiry
```

## Commits

**Every commit stays in the history of `main` for good.** Write it as an engineering record, not a work-in-progress note.

- One coherent change per commit. Don't mix unrelated changes, and don't cut one change into meaningless pieces.
- Title: `<type>(<scope>): <what changes>`, in English, with the types and scopes of pull request titles (below).
- Body, always: what changes and **why** it is needed. Add, when relevant: implementation decisions, changes in behavior or side effects, limitations and follow-up work.
- References, when they exist: issue, requirement, spec, decision record, document, as repository paths, identifiers or URLs. Never invent one.
- No `fix`, `updates`, `changes`, `WIP`, `feedback`, `fix tests` or `address review`: say what was wrong and how it is corrected.
- No tool attribution lines.
- **Tests may fail in the middle of a branch; they all pass before the pull request is opened.** A commit holding approved tests that still fail is normal. Formatting, lint and the secret scan pass on every commit, and type checks on every push (hooks).

```
fix(auth): prevent concurrent refresh token reuse

Two concurrent requests could consume the same refresh token before
its invalidation was saved.

Validate and invalidate the token in one transaction, so it can be
used only once.

Refs: #142
```

Merge commits that only bring one branch into another keep Git's message: they need no justification.

## Updating a published branch

A branch is published once it is pushed. From then on, other branches and agents may build on its commits.

- When an update is needed (a conflict, a dependency on something new), **merge** the target branch into yours.
- Do not rebase, amend or force-push published commits.
- Do not update a branch only because `main` moved: the merge queue tests the combination.
- Pull before you push: the queue may have merged `main` into your branch.

Commits you have not pushed are yours: rebase, squash and reorder them freely, as long as no other branch or agent uses them.

## Pull requests

**One pull request = one merge commit** into its target branch, which keeps every commit of the branch (ADR-0048). Squash and rebase merging are disabled. The merge commit takes the pull request's title and number as its first line and the description as its body.

### Title

[Conventional Commits](https://www.conventionalcommits.org/), in English: `<type>(<scope>): <what this PR does, imperative>`. Checked by CI.

- **Type:** `feat`, `fix`, `refactor`, `perf`, `test`, `docs`, `build`, `ci`, `chore`, `revert`.
- **Scope:** the feature's folder name (`items`, `organizations`; its spec's name when it has one) or the area touched (`auth`, `db`, `ci`, `deps`), in the [glossary](docs/glossary.md)'s words. May be omitted for a change across the repository.
- **Breaking change:** `!` after the scope, and a `BREAKING CHANGE:` line in the description.
- Say what the change does: no generic wording (`fixes`, `updates`, `initialization`).

```
feat(scheduler): send due messages from a periodic task
fix(auth): expire sessions on password change
chore(deps): update SQLAlchemy
```

### Description

The description becomes the body of the merge commit, so write it to be read on its own, years later. Include what is relevant and leave out the rest:

- why the change is needed, and what it does;
- important technical decisions and changes in behavior;
- migration or compatibility points;
- how it was checked, and known limitations;
- references that exist: report, ticket, requirements, decisions, and `Depends on: #12` for a stacked pull request.

No agent logs, conversation, list of files, restating of the diff or checklists. Use the template (`.github/pull_request_template.md`): replace every `<…>` and delete the lines that don't apply.

Write it impersonally, as a record anyone reads: "the notes", "what was decided", never "you", "your decision" or "I want". Keep only what stays true in the history: nothing temporary or conversational (merge order, review time, "waiting for #12", "tests not run yet", replies to a reviewer). Those go in a pull request comment. The same holds for commit messages.

Renovate's pull requests keep the description Renovate writes, since its release notes are what a reviewer reads. Their titles follow the format above and are checked like any other. Renovate writes its own commit messages and may rewrite its own branches (ADR-0038).

### Before merging

- `mise run lint`, `mise run typecheck` and `mise run test` pass locally before you open the pull request.
- All CI checks pass: `main` stays releasable at every merge commit. End-to-end tests run in the merge queue.
- Unfinished work is merged behind a feature flag, off by default, with its `FLAG-CLEANUP` comments and a test with the flag off (ADR-0089).
- No tool attribution lines (`Co-Authored-By` for a tool, "Generated with…") in titles, descriptions or commits. CI checks titles and descriptions; Claude Code's shared settings turn its own attribution off.

### Merging

The merge queue (Mergify) merges pull requests (ADR-0043). A pull request that targets `main` enters the queue when a person who has read it adds the label `queue` and its checks are green (ADR-0093). An agent never adds that label.

The label stays after a push, so the queue would take new commits unread: never push to a pull request that carries the label. To correct it, the label is removed first, and added again after the new reading.

The queue tests the pull request together with `main` and the pull requests ahead of it, on a temporary draft pull request, and does not merge it if that fails or conflicts. Leave those drafts alone.

Merging by hand stays possible, for the day the queue is unavailable. It skips the test of the combination, so it is the exception, and by convention only for a branch that is up to date with `main`. One rule binds a merge by hand too: no merge while CodeQL has an open alert or no result for the pull request (ADR-0095, which also says what to do when CodeQL itself is unavailable).

The rules are files: `.mergify.yml` for the queue, and the rulesets of `main` in `.github/rulesets/`. A change to a ruleset file takes effect when an administrator sends it to GitHub with `mise run repo:configure`; `mise run repo:check` reports any difference (ADR-0102).

## Stacked pull requests

- The bottom pull request targets `main`; each other one targets its parent's branch and says `Depends on: #<parent>`.
- They merge bottom first. When a parent merges, its branch is deleted and GitHub retargets the child to `main`; the child's diff then shows only its own commits.
- No rebase and no force-push to keep a stack in order. To bring a parent's new commits into a child, merge the parent branch into it.

## Code

- Follow [`docs/conventions.md`](docs/conventions.md), the levels and boundaries in `docs/architecture.md`, and the names in the [glossary](docs/glossary.md).
- Every change comes with its tests; a bug fix starts with a test that reproduces it (ADR-0030).
- A new tool, library or pattern that no decision covers needs a decision first.
- Where code would look arbitrary without its reason, cite the decision in a comment: `# ADR-0012: …` in Python, `// RFD-D3: …` in TypeScript.

## Documents: optional, but in the standard format

Nobody is required to write a spec or a report. When you do, use the template, so documents look the same and can be found the same way.

| Document | When it's useful | Where | Template |
| --- | --- | --- | --- |
| **Spec** | A feature big enough to need its requirements and decisions written down | `docs/specs/<CODE>-<slug>.md` | `docs/specs/_template.md` |
| **ADR** | A decision that matters beyond one feature (technology, data model, cross-cutting pattern, security) | `docs/adr/<NNNN>-<slug>.md` | [`docs/adr/_template.md`](docs/adr/_template.md) |
| **Report** | A pull request whose reasoning isn't visible in the code or the spec: decisions taken during the work, approaches abandoned, debugging findings | `docs/reports/<task ID>.md`, or `docs/reports/<CODE>/S<n>_<task ID>.md` for a spec slice | `docs/reports/_report-template.md` |

Format rules:

- **Spec IDs:** a spec code of 2 to 5 uppercase letters (`RFD`); requirements `RFD-R1`, decisions `RFD-D1`, questions `RFD-Q1`, slices `RFD-S1`. Never renumber or reuse an ID. The [default content](docs/default-content.md) keeps its own C-numbers.
- **Tests carry the requirement ID in its exact form**, so `git grep RFD-R1` finds the spec, the tests and the reports together: `@pytest.mark.req("RFD-R1")` in pytest, `it("RFD-R1: rejects over-refund")` in Vitest and Playwright (ADR-0030).
- **ADRs:** one decision per file, numbered in order (cited `ADR-0044`), with a row in [`docs/adr/README.md`](docs/adr/README.md). If two branches take the same number, the second to merge renumbers; CI refuses duplicates. An accepted ADR is not rewritten: a change of mind is a new ADR that supersedes it. Corrections that change no decision are fine (ADR-0005).
- **Task IDs:** `YYYY-MM-DD-HHMMZ_<ticket>_<summary>` (UTC; `none` without a ticket), for example `2026-12-04-0915Z_12_sorting`.
- **One home per piece of information:** a report doesn't restate the spec, it links to it.

## Reading the history

| To see | Command |
| --- | --- |
| One line per merged pull request | `git log --first-parent --oneline main` |
| The same, with their descriptions | `git log --first-parent main` |
| Every commit | `git log --graph --oneline --all` |
| Everything a pull request changed | `git diff <merge-commit>^1 <merge-commit>` |
| Undo a merged pull request | `git revert -m 1 <merge-commit>` |

After such a revert, merging the same branch again brings nothing back: revert the revert first.

`git blame` on a line leads to the commit that wrote it, with its reason; the first merge commit after it on `main` leads to the pull request. `git grep RFD-R1` finds a requirement's spec, tests and reports together.
