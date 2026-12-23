# test(conformance): add the process-level cases of the shutdown and the refused starts

- **Task ID:** 2026-12-22-1130Z_none_conformance-process-cases
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S9 (the process-level cases)
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 3 on test/conformance-auth-completion, base test/conformance-auth-completion
- **Feature flag:** none

## Context
The conformance suite had no `conformance/process/`, though ADR-0124 rule 10 and CTR-R30 ask for it: the proofs of ADR-0080 that no request can show. This adds `CONF-PROC-003` to `CONF-PROC-010` to `contract/behavior-cases.md` and their tests. On a stop signal, readiness fails before connections are refused and keeps failing, the draining delay is waited, a request in progress is still answered, and the process exits cleanly. A process started on a database never migrated, behind the code, or belonging to another project exits with a failure, and a control process on a right database becomes healthy, so a refusal cannot be any other failure.

The suite stays a black box: its container is given the container engine's socket (ADR-0216, proposed) and signals or starts processes of the stack by their Compose service name. The conformance stack gains `api-stop`, a second database server with a one-shot service that makes four databases from the migrated one (`infra/e2e/refusals.sql`), and the processes started on them, in a profile the harness creates.

## Decisions made during the work
- To confirm: the suite holds the engine's socket, which is root-equivalent on the host, and ADR-0216 records it as Proposed. The alternatives were running the cases from the host with the Docker command line (as the pytest harness does) or giving the suite a database address, which CTR-R24 forbids. It is acceptable only for a disposable stack.
- To confirm: the shutdown cases use `api-stop` directly (plain HTTP, not behind the proxy) with a drain of 3 seconds, and the request in progress is a sign-in whose body is sent in two parts, since the production image has no slow route or stream. The stream of the pytest test has no counterpart here.
- To confirm: the "behind" database is made by deleting one row of `alembic_version`, which is specific to the reference's migration tool; ADR-0216 says another backend supplies its own fixture. The case text is neutral. The alternative was a migration command in `contract/commands.md`, which does not exist yet.
- To confirm: the refusal cases assert a non-zero exit only (the log text is not contract) and show the logs on failure; the control case, `CONF-PROC-010`, is what shows the refusals are the application's.
- To confirm: `conformance/process/` is its own Vitest project with no file parallelism (CTR-R30, ADR-0124 rule 9): its files run one after the other, but beside the project of the other cases, not after it, since the cases use processes of their own.
- To confirm: ADR-0216 is numbered 0216 and Proposed; `CTR-S9` stays `todo` since the consumer-application run and the fuzzing job remain.

## Findings
`docker compose up --wait` fails on a one-shot service that no running service depends on, even when it exits with 0, so the second server, its migration and its preparation are in a profile and the harness runs the preparation and creates the processes after the stack is up.

## Open points
- Not built here: the fuzzing job (the next item of the stack) and the run against the consumer application (see the previous report).
- The suite's helpers read the environment in two places (`containers.ts`, `instances.ts`), and `DOCKER_GID` falls back to 0 when the socket is missing; both are left as they are.
- `contract/commands.md` says `serve` exits `0` after an ordered stop, while `CONF-PROC-006` also accepts `143` (the signal re-raised); the two should be aligned.
- A backend other than the reference must supply a "behind" fixture of its own.

## How to check
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `mise run conformance` (needs Docker): every case passes, `CONF-PROC-003` to `010` among them.
- Deliberate faults, each by editing `infra/e2e/conformance.yml` for one run: `APP_SHUTDOWN_DRAIN_SECONDS: "0"` on `api-stop` fails `CONF-PROC-004`; pointing `api-behind` at the database `app` fails `CONF-PROC-008`.

## Verification
- `mise run conformance`: 34 files, 191 cases passed.
- Fault, drain of 0: `FAIL process/shutdown.test.ts > CONF-PROC-004 ... AssertionError: expected 0.165 to be greater than or equal to 2.5` (the other shutdown cases passed). Fault, `api-behind` on the migrated database: `× CONF-PROC-008: refuses a database that is behind the code 61000ms` (the process kept running). Both runs were before the review's fixes to the tolerance (now 0.3 s) and the control case.
- Review: the correctness reviewer found that the refusal cases passed on any non-zero exit (fixed with the control case and the logs), a missing error listener in the probe, a loose drain margin, an accepted status below 500, an understated ADR and the missing serial group (fixed); the design reviewer found stale "addresses only" statements (fixed), an unused log reader (now used), a vacuous assertion (removed) and duplicated helpers (left). The arbiter's triage of these found no blocking finding open.
