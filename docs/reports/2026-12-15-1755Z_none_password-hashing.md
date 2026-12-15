# feat(auth): hash passwords with Argon2id under a memory budget, and add the benchmark command

- **Task ID:** 2026-12-15-1755Z_none_password-hashing
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 35 of 66 on build/services-and-roles, base feat/auth-tables
- **Feature flag:** none

## Context
The authentication package gets its password hashing, as ADR-0019 describes it. `foundation_auth.passwords` hashes and checks a password with Argon2id (pwdlib over argon2-cffi) and explicit parameters, never the library's defaults: 19456 KiB, 2 iterations and 1 lane, OWASP's minimum configuration. A check returns a frozen outcome, accepted (with a new hash when the stored one was made with other parameters) or rejected. A `PasswordHashing` value hashes in a pool of threads of its own, whose size is the memory budget divided by the memory of one hash and by the number of processes, and checks an unknown account against a dummy hash made at start, so it costs about what a known one does. Passwords are never truncated or normalized. The backend reads five new settings (the three parameters, the memory budget in MiB, the number of hashing processes), listed in `contract/settings.md`, and the command `python -m app.argon2_benchmark` reports the latency of a hash and the peak memory of the workers for N concurrent hashes × M processes, on the machine it runs on. The contract gets its part of this: the password section of `contract/stored-formats.md` now names the settings, defaults and rules, `contract/auth-vectors.json` holds password vectors that a test of the package verifies, and `contract/commands.md` lists the benchmark. Nothing calls the hashing yet: sign-up and sign-in come later.

## Decisions made during the work
- To confirm: the benchmark command is named `argon2_benchmark` (`python -m app.argon2_benchmark`). The contract reserved "the Argon2 benchmark" without a name, and the command table's names are word characters only. Alternatives: `argon2-benchmark`, `password_benchmark`. Logged in agent-log.
- To confirm: the defaults are OWASP's minimum (19456 KiB, 2, 1), a memory budget of 256 MiB and one process, which gives 13 concurrent hashes. ADR-0019 asks for the minimum and a budget in configuration but gives no budget value; 256 MiB is a cautious figure for a small instance. Logged in agent-log.
- To confirm: when the budget is smaller than one hash, the pool still has one thread, so sign-in is slow instead of impossible. The alternative was to refuse to start; a too-small budget is an operator's choice that the benchmark makes visible, and refusing would stop the whole application over it.
- To confirm: the settings are named `APP_ARGON2_*` (not `APP_PASSWORD_HASH_*`) because an existing test refuses any settings field whose name contains "password", to catch a secret shown in the settings' text. Alternative: allow-list these five names in that test.
- To confirm: the number of processes that share the budget is its own setting, `APP_ARGON2_PROCESSES`, because the application has no setting for its number of workers (one process per container, ADR-0087) and the ADR's formula needs it.
- To confirm: the hashing is a dependency of the package, `pwdlib[argon2]==0.4.2` (exact, with argon2-cffi 25.1.0 underneath), the library ADR-0019 names; the backend gets it through the package. No new record was needed.
- To confirm: the password vectors use small parameters (1024 KiB, 1 iteration) so the test is fast; the check reads each string's own parameters, so they prove the format and not the cost. Token and address vectors are not in the file yet: their code is not built.
- To confirm: a password is hashed exactly as typed, with no Unicode normalization (ADR-0019 only forbids truncation). NIST SP 800-63B advises normalizing (NFKC); the same characters typed in another Unicode form would then fail to sign in. Changing this after hashes exist needs a migration path, so decide it before sign-up is built. Logged in agent-log.
- The server-side pepper of ADR-0019 ("possible, not enabled by default") is not built: nothing in the record asks for its setting yet.
- The benchmark runs its workers in separate processes started with `spawn`, so each worker's peak memory is its own, and adds each worker's peak; the figure includes the worker's interpreter and imports (tens of MiB), which the command's output says.

## Open points
- Peak memory is read from the workers' maximum resident size, so on a machine with a different page or accounting scheme the figure is approximate. The operator reads it as an order of magnitude when setting the budget.
- No route calls the hashing yet; the thread pool and the dummy hash are created by `create_password_hashing`, which the sign-up work will call at start and close with `shutdown()` when the process stops.
- A stored hash made with a larger memory cost than the current setting is verified at its own cost until it is replaced, so lowering the memory setting does not lower the memory in use at once.
- The benchmark does not make its worker processes start together: a fast worker may take a second task before another starts, which understates contention between processes a little. A barrier would fix it; the figures stay good enough to size a budget.
- The benchmark and the settings guard the numbers they take (rounds, counts, memory per lane); the secret scan's exceptions for the three vector passwords name the file and line but no commit, which the commit hook's scan requires.
- Rate limits before hashing (ADR-0085) are a later item.

## How to check
- `mise run lint`, `mise run typecheck` and `mise run test:unit` pass.
- `uv run --directory packages/auth pytest` runs the package's tests, among them the vectors of `contract/auth-vectors.json` and the budget arithmetic.
- `uv run --directory backend python -m app.argon2_benchmark --concurrent 1,4 --rounds 2` prints a table; with `--json` it prints the document `contract/commands.md` describes. `--processes 1,2` adds the processes dimension.
- Setting `APP_ARGON2_MEMORY_KIB=4` with the default parallelism of 1 makes the application refuse to start, naming the setting.

## Verification
- `mise run lint`: passes (Ruff, import contracts, contract checks). `mise run typecheck`: passes (backend 103 files, package 9 files).
- The package's tests: 26 pass, among them the three contract vectors, the outdated-parameters re-hash, no truncation, the dummy hash being the one checked for an unknown account, cancelled requests never letting more hashes run than the budget allows, and a benchmark run with two processes. The backend's unit tests: 377 pass, with the settings and commands contract tests on the new rows; the scripts' tests: 734 pass.
- Benchmark on this machine with the defaults: median 65 ms for one hash, 70 ms for four at once, peak memory 66 MiB for one worker and 124 MiB for four hashes at once.
- Review, one round with three reviewers (correctness, design, risk): one blocking finding, raised by all three: a semaphore around the default thread pool gives a slot back when a request is cancelled while its thread goes on using memory, and shares the pool with email work. Fixed with a thread pool of the hashing's own, sized from the budget, and a test that cancels requests. Also fixed: `--rounds` below 1 crashed (now a usage error), a process count below 1 was silently read as 1 (now refused), the unknown-account test did not prove the dummy hash was used, and the settings rule had no test. Left, as minor: the defaults of the budget and processes live in the package beside the hash defaults, the benchmark's workers do not start together, the vectors have no decomposed-Unicode or trailing-space case (they would prove the normalization choice, which is a To confirm item), and the secret-scan exceptions carry no commit. No finding was rejected, so the arbiter was not needed.
