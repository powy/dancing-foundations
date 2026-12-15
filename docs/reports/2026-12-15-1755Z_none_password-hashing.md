# feat(auth): hash passwords with Argon2id under a memory budget, and add the benchmark command

- **Task ID:** 2026-12-15-1755Z_none_password-hashing
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 35 of 66 on build/services-and-roles, base feat/auth-tables
- **Feature flag:** none

## Context
The authentication package gets its password hashing, as ADR-0019 describes it. `foundation_auth.passwords` hashes and checks a password with Argon2id (pwdlib over argon2-cffi) and explicit parameters, never the library's defaults: 19456 KiB, 2 iterations and 1 lane, OWASP's minimum configuration. A check returns a frozen outcome, accepted (with a new hash when the stored one was made with other parameters) or rejected. A `PasswordHashing` value hashes in a thread, behind a semaphore whose size is the memory budget divided by the memory of one hash and by the number of processes, and checks an unknown account against a dummy hash made at start, so it costs about what a known one does. Passwords are never truncated or normalized. The backend reads five new settings (the three parameters, the memory budget in MiB, the number of hashing processes), listed in `contract/settings.md`, and the command `python -m app.argon2_benchmark` reports the latency of a hash and the peak memory of the workers for N concurrent hashes × M processes, on the machine it runs on. The contract gets its part of this: the password section of `contract/stored-formats.md` now names the settings, defaults and rules, `contract/auth-vectors.json` holds password vectors that a test of the package verifies, and `contract/commands.md` lists the benchmark. Nothing calls the hashing yet: sign-up and sign-in come later.

## Decisions made during the work
- To confirm: the benchmark command is named `argon2_benchmark` (`python -m app.argon2_benchmark`). The contract reserved "the Argon2 benchmark" without a name, and the command table's names are word characters only. Alternatives: `argon2-benchmark`, `password_benchmark`. Logged in agent-log.
- To confirm: the defaults are OWASP's minimum (19456 KiB, 2, 1), a memory budget of 256 MiB and one process, which gives 13 concurrent hashes. ADR-0019 asks for the minimum and a budget in configuration but gives no budget value; 256 MiB is a cautious figure for a small instance. Logged in agent-log.
- To confirm: when the budget is smaller than one hash, the semaphore still allows one hash, so sign-in is slow instead of impossible. The alternative was to refuse to start; a too-small budget is an operator's choice that the benchmark makes visible, and refusing would stop the whole application over it.
- To confirm: the settings are named `APP_ARGON2_*` (not `APP_PASSWORD_HASH_*`) because an existing test refuses any settings field whose name contains "password", to catch a secret shown in the settings' text. Alternative: allow-list these five names in that test.
- To confirm: the number of processes that share the budget is its own setting, `APP_ARGON2_PROCESSES`, because the application has no setting for its number of workers (one process per container, ADR-0087) and the ADR's formula needs it.
- To confirm: the hashing is a dependency of the package, `pwdlib[argon2]==0.4.2` (exact, with argon2-cffi 25.1.0 underneath), the library ADR-0019 names; the backend gets it through the package. No new record was needed.
- To confirm: the password vectors use small parameters (1024 KiB, 1 iteration) so the test is fast; the check reads each string's own parameters, so they prove the format and not the cost. Token and address vectors are not in the file yet: their code is not built.
- The server-side pepper of ADR-0019 ("possible, not enabled by default") is not built: nothing in the record asks for its setting yet.
- The benchmark runs its workers in separate processes started with `spawn`, so each worker's peak memory is its own, and adds each worker's peak; the figure includes the worker's interpreter and imports (tens of MiB), which the command's output says.

## Open points
- Peak memory is read from the workers' maximum resident size, so on a machine with a different page or accounting scheme the figure is approximate. The operator reads it as an order of magnitude when setting the budget.
- No route calls the hashing yet; the semaphore and the dummy hash are created by `create_password_hashing`, which the sign-up work will call at start.
- Rate limits before hashing (ADR-0085) are a later item.

## How to check
- `mise run lint`, `mise run typecheck` and `mise run test:unit` pass.
- `uv run --directory packages/auth pytest` runs the package's tests, among them the vectors of `contract/auth-vectors.json` and the budget arithmetic.
- `uv run --directory backend python -m app.argon2_benchmark --concurrent 1,4 --rounds 2` prints a table; with `--json` it prints the document `contract/commands.md` describes. `--processes 1,2` adds the processes dimension.
- Setting `APP_ARGON2_MEMORY_KIB=4` with the default parallelism of 1 makes the application refuse to start, naming the setting.

## Verification
- `mise run lint`: passes (Ruff, import contracts, contract checks). `mise run typecheck`: passes (backend 103 files, package 9 files).
- The package's tests: 25 pass, among them the three contract vectors, the outdated-parameters re-hash, no truncation, and a benchmark run with two processes. The backend's contract tests for settings and commands pass with the new rows.
- Benchmark on this machine with the defaults: median 65 ms for one hash, 70 ms for four at once, peak memory 66 MiB for one worker and 124 MiB for four hashes at once.
- Review: not run as a separate step in this session; see the first To confirm items for what deserves a look.
