# ADR-0096: One Ruff configuration for every Python project of the repository

- **Status:** Accepted
- **Date:** 2026-12-12
- **Topic:** Backend
- **Related:** completes ADR-0013 (the rule set is in `ruff.toml` at the root) and ADR-0012 (one `.python-version` per Python project)

The repository holds two Python projects since the backend exists: `scripts/` (the repository's own checks) and `backend/` (the application). The authentication package (ADR-0046) will be a third. ADR-0013 says where the rule set is, and says nothing about a second project.

**What is decided.**

- **One `ruff.toml`, at the root, for every Python file.** Ruff runs from the root, over the whole repository, with the version pinned in `scripts/` (`uv run --project scripts ruff`). A rule is selected once; a file that must not obey it is listed in that file's `per-file-ignores`, with the reason.
- **Rules that concern one folder are selected for all and ignored elsewhere.** The docstring rules apply to the `api.py` of each platform module, and the bans of ADR-0047 to the application: the selection is global and a negated pattern (`"!backend/src/app/platform/*/api.py"`) ignores the rule everywhere else.
- **A project does not carry a configuration of its own.** Ruff reads the closest configuration file to each file and does not merge it with the one above, so a `backend/ruff.toml` would have to repeat the whole rule set, and the two would drift.
- **When the authentication package leaves the repository** (ADR-0072), it takes a copy of `ruff.toml`, as it takes a copy of its other configuration; the copy is then its own.
- **An exception to a ban of ADR-0047 inside a repository check** (reading the environment or the clock where the check starts) is written at the line, `# noqa: TID251`, so the other bans keep applying to the file. A `per-file-ignores` entry for the rule would switch off the bans on libraries too, as Ruff ignores a rule for a whole file.

| Option | Pros | Cons |
| --- | --- | --- |
| **One `ruff.toml` at the root (chosen)** | One rule set, one place to read it; a rule added for a decision (ADR-0013) is added once, with its fault in `scripts/tests/test_lint_rules.py`; one command lints everything | A rule specific to one folder is written as an ignore everywhere else; the authentication package copies the file when it leaves |
| One configuration per project, each extending a shared one | A project can tighten or relax a rule on its own | `extend` replaces a table such as the banned APIs instead of completing it, so each project repeats it; a project's rules are read in two files |
| One configuration per project, no sharing | Each project is self-contained | The rule sets drift; a decision's rule is added in each, with its own fault |

**Justification.** The rules come from decision records that apply to all Python code of the project, not to one project. The cost of one file is a few negated patterns; the cost of several is a rule set nobody can state in one sentence.
**Depends on:** ADR-0012, ADR-0013, ADR-0047.
