# test(auth): the consumer project, which runs the built authentication package alone

- **Task ID:** 2026-12-16-0545Z_none_consumer-project
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S9 (in part)
- **Ticket:** none
- **PR:** none yet · Stack: 50 of 66 on build/services-and-roles, base test/security-suite
- **Feature flag:** none

## Context
ADR-0073 asks for proof that the authentication package can be used by an application that is not this backend. A new folder, `packages/auth/consumer-test/`, holds a minimal FastAPI application, `consumer_app`, and its scenarios. `mise run test:consumer` builds the package's wheel, makes a fresh virtual environment, installs into it the wheel, the consumer and their declared dependencies, and runs the scenarios with the interpreter in isolated mode, from another folder and with no `PYTHONPATH`, so the package is the installed copy and never `packages/auth/src`. The consumer provides what ADR-0072 lists: the unit of work, the email port as an outbox table, the rate-limit port as its own in-memory store (it limits sign-in), one extra sign-up field (the name of the organization) and a transactional extension that creates a personal organization with a foreign key to `accounts`. It has its own migration series that depends on the package's revision creating `accounts`, and both series are applied by `upgrade heads`. The scenarios are installation, migrations (and a second run that changes nothing), sign-up with the extra field stored, the foreign key, sign-in and sign-out with equal answers for a wrong password and an unknown address, password reset ending sessions and keeping the business reference, sign-in limited by the consumer's store, an existing address getting a notice and no link, a refused short password writing nothing, and a failing extension leaving no account, no organization and no queued email, with the sign-up link still unused. The scenarios run in the `database` job of CI, which a change to the package already starts. The upgrade test from the previous published version is not written: the package has no second release, and it comes with that release. Running `conformance/auth/` against the consumer, the other half of CTR-S9's "usable alone", is not done either, so the spec's status for CTR-S9 stays as it is.

## Decisions made during the work
- To confirm: the consumer is a pytest suite over the application served in process (ASGI), not a run of `conformance/auth/` against a started consumer.
  Why: the consumer's routes are its own and not the contract's, and `conformance/auth/` needs the contract's routes, CSRF, rate limits and the mail catcher. Alternative: build those routes in the consumer, which would copy most of the backend. Recorded in agent-log. If wrong: a follow-up item adds the routes and a `conformance` entry that runs `auth/` alone.
- To confirm: no upgrade scenario now, and none simulated.
  Why: the roadmap says to wait for the second release and say so. Recorded in agent-log and in `packages/auth/AGENTS.md`.
- To confirm: the scenarios run as a step of the existing `database` job, not a new job.
  Why: that job has the test server, and a change under `packages/auth/` already starts it (`ci_plan.py`), so no new job and no change to the plan. Alternative: a job of its own, with its own cost of installing the tools.
- To confirm: the consumer's tests take the server's roles from the environment, with the defaults of `.env.example` (disposable local services, ADR-0050), and the test passwords are generated at each run, so no secret-shaped literal is committed.
- To confirm: the consumer has no CSRF check, email delivery or mypy run. It is a fixture to show the boundary, and says so in its docstring; the rules are the application's business (ADR-0072).
- To confirm: `ruff.toml` is unchanged; the few lines that read the environment or the clock carry a `noqa: TID251` with their reason.

## Findings
The package has services and no routes: ADR-0072 speaks of routes the application mounts, but what exists is the services, so the consumer writes its own handlers, in about 150 lines. The services were enough: nothing in the package needed a change to be used from outside, and no module imports the backend.

## Open points
- Upgrade from the previous published version: with the package's second release (ADR-0073).
- `conformance/auth/` against the consumer (CTR-R28, CTR-S9): needs the contract's routes in the consumer.
- The consumer's own code is not type-checked by `mise run typecheck`.

## How to check
From a fresh checkout of the branch, with Docker: `mise run setup`, then `mise run test:consumer` (starts the test services, builds the wheel, installs it into a temporary environment, runs 10 scenarios), then `mise run lint`.

## Verification
`mise run test:consumer`: 11 passed, twice in a row after the review's fixes (an earlier run of 10 found one flaky test (a first run found one flaky test, caused by test addresses cut from the start of a time-ordered identifier, now cut from its end). `mise run lint`, `mise run typecheck` and `mise run test:unit` (735, 473 and 182 passed) pass; the secret scan found nothing after the test passwords were generated. Red-test gate: the scenarios exercise the package as it is, so none was red first; the arbiter was not asked. Review: one round of the correctness reviewer. Fixed: the wheel is now installed by its path and built from the source distribution, and the test reads where it came from (an index could have supplied a `foundation-auth` of its own); the rate-limit port, missing, is now implemented and tested; the failing-extension test now catches the extension's own exception, after its writes; the sign-out cases send the old cookie again to prove the server ended the session; the second migration run compares the schema; the expected heads come from the installed package; `depends_on` names the revision that creates `accounts`; `alembic`, `pydantic` and `anyio` are declared. Left: transitive dependencies are resolved at each run, not pinned to a lock (the declared ones are exact).
