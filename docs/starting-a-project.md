# Starting a project from this foundation

This guide is for the person who starts a new project from this repository. It belongs to the foundation only: it is deleted from the new project once its steps are done (last step). The new project depends on nothing from the foundation, and its documents describe the project, not how the foundation was built; one line in its first commit records where it started, so a flaw found later in the foundation can be traced to the projects that carry it.

It is not a decision record. The decision register (`docs/adr/`) describes how a project is built; this guide describes the few things a person does once, at the start.

## Principles

- **The new project is independent.** It is not linked to this foundation, nor to the other projects started from it. It receives no later update from the foundation. Code meant to be shared between projects is a versioned package, updated like any dependency (ADR-0046). A special case that needs a link is decided when it appears.
- **The decisions become the project's own.** The project keeps the decision register as it is and continues from the next free identifier (ADR-0005). Two projects will therefore give the same identifier to different decisions; this is expected, since they are not linked.
- **Its own history.** The project starts with a fresh git history, not the foundation's. The foundation's commits are about building a foundation; the reasons behind its code are in the decision records and the `ADR-NNNN` references in comments, not in `git blame`. A fork was not kept: it stays linked to its parent.
- **What stays the project's own.** The decision register and its changelog, the glossary (ADR-0090), the default content, the agent instructions (AGENTS.md at the root, in `backend/` and `frontend/`, `CLAUDE.md`, the empty `.agents/skills/` folder with its README, `.claude/settings.json`) and the project kit's files (`CONTRIBUTING.md`, `docs/conventions.md`, the templates). Later improvements to the kit reach the project through the kit's own installation, not through the foundation.

## Steps

1. **The authentication package comes from its own repository.** The package lives in the foundation as a path dependency until a second project uses it (ADR-0046), and a new project is that second project. If it has not been extracted yet, extract it first: its own repository, a tagged release, the foundation switched to it. The new project then installs it from the tag and receives fixes as dependency updates (ADR-0038). Copying it into the project instead would leave copies that drift apart, and security fixes would no longer reach every project.
2. **Create the repository with a fresh history.** On GitHub, the foundation is a template repository, and "Use this template" creates a repository whose history starts with one commit; elsewhere, start from an export of the files and `git init`. The first commit's message names the foundation version it started from (release tag, or commit if untagged), for example `chore: start from dancing-foundations v1.4.0`.
3. **Choose the license.** This is a decision of the person starting the project. Replace or remove the `LICENSE` file: copied unchanged, it would state a license that nobody chose for the new project (ADR-0039).
4. **Rename.** The project and package names; the Docker Compose project name and the ports (ADR-0035); the project name stored in the database for the start-up identity check (ADR-0080).
5. **Remove the foundation's own documents.** The foundation's reports: `docs/reports/` is emptied, keeping its README and template; they point to pull requests of the foundation, which the fresh history does not contain, and remain readable in the foundation's repository at the version named in the first commit. The brief used to build the foundation (`PROJECT-BRIEF.md`) is not part of the foundation's repository; if a copy is there, remove it.
6. **Remove what the project does not need** (next section).
7. **Set the merge rules on the new repository** (ADR-0043, ADR-0048, ADR-0093, ADR-0210). They live outside the files, so a new repository starts without them. Three steps are manual:
   - in the settings of Actions, require an approval before running workflows for all outside contributors;
   - install the Mergify application on the repository;
   - install the Renovate application (<https://github.com/apps/renovate>) on the repository: without it, `renovate.json` does nothing (ADR-0038).

   Then, signed in with `gh` as an administrator of the repository, run `mise run repo:configure` (`-- --dry-run` lists its calls without making them). It sets merge commits only with the pull request's title and description as the message, branches deleted at merge, the label `queue`, CodeQL's default setup off, and sends the three rulesets of `main`. It refuses to send `main-pull-requests.json` before Mergify is installed, and `main-code-scanning.json` before the CodeQL workflow has run on `main` (before the first results, the rule blocks every pull request, ADR-0095): once the workflow has run, run the task again. To change a rule later, edit its file and run the task again. `mise run repo:check` lists any difference between GitHub and the files without changing anything. Never run these in CI.

   A private repository on GitHub's free plan has no rulesets: there, only the convention protects `main` (ADR-0043). A private repository without GitHub Code Security has no CodeQL: remove it (next section) and do not send `main-code-scanning.json`, which would block every pull request.

   These rules suit one person working with agents. A project with several people's accounts reviews them first: it can require approvals instead of the label (ADR-0093).
8. **Delete this guide**, and its line in `docs/README.md`.

## What can be removed

A high-level explanation, not a procedure file by file. The exact content of each part is listed here when the part is built.

Removing a part means removing, in general: its folders, its tables with their entries in the retention registry (ADR-0079), its mise tasks, its CI jobs and its operations commands (ADR-0074).

| Part | Can be removed | Note |
| --- | --- | --- |
| Sign-in through an external identity provider (the OIDC adapter) | Yes | Email and password sign-in remains (ADR-0017) |
| File storage | Yes | With the attachments of the example entity (ADR-0055–ADR-0059) |
| Invitations | Yes | For a project without shared organizations (C11) |
| The Activity page | Yes | The audit log itself stays (ADR-0077) |
| The French draft translation | Yes | The translation mechanism stays (ADR-0076) |
| The README's screenshots | Yes | Or adapt the script and take them again. The section of the README, `docs/screenshots/` and its line in `docs/README.md`, `e2e/screenshots/`, `e2e/screenshots.config.ts` and their names in `e2e/tsconfig.json`, the task `screenshots` of `mise.toml` and its line in `AGENTS.md`, `scripts/tests/test_screenshots.py` and its marker in `scripts/pyproject.toml`, and the rule of the README in `ci_plan.py` with its test |
| Webhooks | Yes | For a project that receives none (ADR-0066) |
| The merge queue | Yes | A choice of tooling (ADR-0037) |
| CodeQL | Yes, and necessarily on a private repository without GitHub Code Security | `.github/workflows/codeql.yml`, `.github/rulesets/main-code-scanning.json`, `scripts/tests/test_codeql_workflow.py`, the line `check-success = CodeQL` of `.mergify.yml` (if that line stays, no pull request ever enters the queue), and their names in `test_ci_workflow.py` (the one job with its own permissions) and `test_merge_rules.py` (the ruleset files, and the check the queue waits for) (ADR-0095) |
| Organizations | No | Every table and route is built on them (ADR-0044); a project that never shows them hides the selector (ADR-0054) |
| The authentication package | No | Accounts, sessions and sign-in depend on it (ADR-0046) |
