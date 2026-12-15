# feat(backend): add the release flag mechanism and its cleanup check

- **Task ID:** 2026-12-12-1525Z_none_feature-flags
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 9 of 17 on build/services-and-roles, base feat/instrumentation
- **Feature flag:** none

## Context
Unfinished work can now merge behind a release flag (ADR-0089). The flags are one typed list, `FLAGS` in `backend/src/app/core/flags.py`, empty for now. A flag has a snake_case name, a description, a link to its spec or ticket, a default (off) and a mark for the frontend. `FLAG_<NAME>` overrides a flag for an environment; the values are read once, with the other settings, into `Settings.enabled_flags`, and every flag not set by its own variable is on in the test environment. The state of every declared flag is written to the start-up log. A route is gated with `dependencies=[Depends(require_flag(FLAG))]`, which answers 404 while the flag is off, the same answer as for an unknown route, and the route stays in the OpenAPI schema so the generated client does not depend on the configuration.

A new check, `repo_checks.flag_cleanup`, runs in `mise run lint`. It fails when a declared flag has no `FLAG-CLEANUP(<name>)` comment, and when such a comment names a flag that is not declared (documents and the check's own tests are not read). It also prints a warning, which never fails the job, for each flag declared more than eight weeks ago, its age taken from the first commit that wrote its name in the flag list. The lint job of CI fetches the whole history for that purpose.

## Decisions made during the work
- To confirm: the cleanup check is a step of `mise run lint`, and the `lint` CI job now fetches the full history, instead of a job of its own.
  Why: one command for every static check, and no new job to plan and aggregate; a flag's age needs the history. Alternative: a separate job planned for the backend and scripts paths. Logged in the agent-log.
- To confirm: `load_settings` reads the process environment for `FLAG_<NAME>` at one line marked `noqa: TID251`, with an injectable mapping for tests; the flags are not fields of `Settings` read by pydantic.
  Why: the variables depend on the declared list, so no field can name them, and Ruff bans `os.environ` elsewhere. Alternative: build a settings model for the flags at run time. Logged in the agent-log.
- To confirm: in the `test` environment every flag without its own variable is on, and a variable can turn one off for its off-path test; the `test_settings` fixture has every declared flag on.
  Why: ADR-0089, point 6. Alternative: only the fixture does it, leaving a test process started with `APP_ENVIRONMENT=test` on defaults.
- To confirm: a flag variable accepts `true`, `false`, `1` and `0` (any case); anything else refuses the start, naming the variable and never its value.
  Why: a typo in a release flag must not silently leave it off or on. Alternative: pydantic's wider boolean words.
- To confirm: the age is the first commit in which the quoted name appears in the flag list file, found with `git log -S`. A name merely written in a comment there counts as declared from that commit; a rename restarts the age.
  Why: no date to write, as ADR-0089 asks. Alternative: parse each commit's version of the file, slower and no more exact in practice.

## Open points
- The frontend's part of ADR-0089 is not built: `FlagDefinition.frontend` is declared but nothing reads it, since `GET /api/config` (ADR-0082) does not exist yet.
- A route behind an off flag answers 404 to a well-formed request; a malformed JSON body still gets 422 and a wrong method 405, because FastAPI reads the body before the dependencies. The schema is public by ADR-0089 point 4, so nothing leaks.
- `APP_ENABLED_FLAGS` would fill `Settings.enabled_flags` on a bare `Settings()`; `load_settings` overwrites it. No test shows that the lifespan writes the start-up flag line.
- The cleanup check does not read documents, `infra/`, `.env.example` or `renovate.json`, whose changes start no lint job.

## How to check
- `mise run lint` prints `0 declared flag(s); every one has its cleanup comment.`
- `uv run --locked --directory scripts pytest tests/test_flag_cleanup.py` and `uv run --locked --directory backend pytest tests/test_flags.py`.
- `mise run typecheck`, `mise run test:unit`, and `mise run test` with the test services up.
- By hand: in a scratch repository, commit a flag list declaring a flag with no comment, and a file with a cleanup comment naming another flag; `uv run --locked --project scripts python -m repo_checks.flag_cleanup <folder>` exits 1 with an error for each, plus a warning for a flag older than eight weeks.

To verify on GitHub: the `lint` job checks out with the full history and prints no error for the empty list; the `checks` job stays green.

## Verification
- `mise run lint`: passes (Ruff, format, 5 Import Linter contracts, flag check, zizmor).
- `mise run typecheck`: no issue in 36 files of `scripts/` and 53 of `backend/`.
- `mise run test:unit`: 166 passed, 43 deselected (the tests marked `database`).
- `mise run test`: 209 passed.
- Seen failing, on a scratch repository with a real history: a declared flag without a comment (exit 1, error naming the flag); a comment naming an undeclared flag (exit 1, error naming the file and line); a flag declared 48 weeks before (warning, exit 0 when nothing else is wrong). The same three cases are tests of `scripts/tests/test_flag_cleanup.py`, the last on a fixture history with dated commits.
- Passes with a flag declared in the tests only (`backend/tests/test_flags.py`): off answers 404 like an unknown route, on answers 200, the OpenAPI schema is the same either way, the state is in the start-up log.
- Red-test gate: the arbiter's approval of the tests was not asked; they were written together with the code.
- Review: one round, correctness and design reviewers (the risk reviewer was not needed: no authentication, data or public contract). No blocking finding, so the arbiter was not asked. Fixed: the start-up log wrote the flags as a mapping, which the redaction filter would have hidden for a name such as `token_refresh` (now two lists, with a test); the `load_settings` tests proved nothing with an empty list (now with test definitions); a cleanup comment with no text after the colon passed (now refused); the check read files whose changes start no lint job. The rest is under "Open points".
