# test(e2e): run the production image behind an HTTPS proxy and test its health page

- **Task ID:** 2026-12-12-1838Z_none_end-to-end-stack
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 15 of 17 on build/services-and-roles, base build/production-image
- **Feature flag:** none

## Context
The repository now has an end-to-end stack and one Playwright smoke test. The stack runs the production image in its production settings behind Caddy, which makes its own certificate for `localhost` (`tls internal`), with a database in memory that has the two roles and a release step that applies the image's migrations as the owner (ADR-0034, ADR-0082). The suite runs in Playwright's official container, which shares the proxy's network namespace, so the address stays `https://localhost` with no port published and nothing installed on the machine. The application trusts forwarded information from the proxy's one fixed address only (ADR-0087). The smoke test loads the health page over HTTPS, checks the security headers, fails on any violation of the content security policy that the browser reports, and sees the API's health. ADR-0101 (proposed) records the choices the earlier records leave open: Caddy, the container, the address, the fixed proxy address and the queue rule.

`mise run e2e` builds the image, installs the suite's packages from its lockfile, starts the stack, runs the container and removes the stack whatever the result. The suite lives in `e2e/` with its own packages and lockfile, which the dependency scan reads; its lint and types run with `mise run lint` and `typecheck`, and with the commit and push hooks. The suite runs in the merge queue only: a workflow of its own starts the job `end-to-end` on a draft pull request opened by the queue's account, and `.mergify.yml` asks for that check when it merges, not when a pull request enters (ADR-0043). The queue also refuses a skipped check and tests on drafts only, since a skipped check counts as a success. The final check of a pull request does not wait for the suite.

The first run found a real fault: zod probes for `eval` with `new Function`, which the browser reports as a `script-src` violation under the policy of ADR-0099, although the probe is caught. The frontend now sets zod's `jitless` option in a module of its own, imported first.

## Decisions made during the work
- To confirm: Caddy with its internal authority as the proxy, in the test stack only, recorded as ADR-0101 (proposed). The alternatives were nginx and Traefik, both needing more of our own configuration for a certificate. Logged as a decision.
- To confirm: the container of the suite shares the proxy's network namespace, so `https://localhost` is kept and neither ADR-0034 nor ADR-0082 needs a correction. The alternatives were a host name inside Docker with a resolver rule, and publishing port 443 on the machine.
- To confirm: the job `end-to-end` is a workflow of its own (`end-to-end.yml`) with a job-level condition, the same as the text check's, and is asked for in `merge_conditions` only. A job planned in `ci.yml` would make a skip fail the final check. Because a skipped check counts as a success in Mergify, `.mergify.yml` also holds `-check-skipped = end-to-end` and `allow_inplace_checks: false`, so a pull request is never tested on its own branch where the suite is skipped. Both options come from Mergify's documentation as remembered, and were not run: ADR-0043 already lists on the repository that the suite runs on the drafts and not before.
- To confirm: zod is set to `jitless` (parsing is a little slower) instead of allowing `unsafe-eval`, which would weaken the policy, or ignoring the browser's report. ADR-0099 and `frontend/AGENTS.md` say so.
- To confirm: the stack's tests are pytest tests marked `e2e` in `scripts/`, run by `mise run e2e`, which start and remove the stack in a fixture and run Playwright's container as one test; the files are also checked by unit tests. The alternative was a shell or Python wrapper.
- To confirm: the forwarded HTTPS information is checked at the level of configuration (the address of the running proxy, the settings the application computes in the running container, uvicorn's allow-list). No route or redirect of the application depends on the scheme yet, so no behavior can be observed; the cookie test of ADR-0082 is the first that can. A debug route was refused.
- To confirm: one smoke test in Chromium only; the three browsers join with the cookie test of ADR-0082.
- To confirm: the suite has its own folder, packages, lockfile and Biome configuration (`e2e/`), apart from the frontend, so the image build never reads it. The proxy has a fixed address, outside the range Docker gives the other containers; a second copy of the stack on one machine changes the `E2E_*` values.
- To confirm: Renovate groups `@playwright/test` and the Playwright image, since a test keeps their versions equal.
- Review: three reviewers read the branch. Blocking, fixed: `test:unit` did not install the suite's packages that the hook tests need; the stack took the name of the development services when `.env` sets it, and its cleanup would have removed them; a skipped end-to-end check would have counted as a success. Also fixed: zod's option moved to an import-first module, `setup` installs the suite, `npx` cannot download an unpinned Playwright, the container gets its own shared memory instead of the machine's, startup failures show the containers' output, and a test says no other job takes the name `end-to-end`. Left as they are: repeated helpers between the three Docker test files (the same pattern exists already), and the English texts the smoke test reads.

## Findings
- The static check of the built files (no `eval`, no inline script) could not see zod's probe: only a browser reports it. This is what ADR-0099 expected from this suite.
- The git-hook tests link the installed `node_modules` of the checkout into their temporary repository, and pnpm's check before a run then rewrites that folder's links to point into the temporary folder. After the unit tests the installed frontend and suite stop working until the next `pnpm install`; `mise run` repairs them, since its tasks install first. It was already so for the frontend.
- `mise run scan:dependencies` fails on the frontend lockfile, not on the suite's: twelve `@bytecodealliance` packages (a dependency of the translation tooling) are under `Apache-2.0 WITH LLVM-exception`, which ADR-0094's list does not accept, and newer advisories name `cross-spawn` and `js-yaml`. The suite's lockfile has no finding. Accepting the license is a change to ADR-0094, not made here.

## Open points
- The queue's behavior is not verified: that the job runs on the drafts and not before, that the two Mergify options do what is described, and that the check blocks a merge when it fails.
- The worker, Mailpit and the other browsers join the stack with the things that need them. The cookie test of ADR-0082 is the first test of the forwarded scheme.
- The first run pulls the Playwright image (about 2 GB). Two advisories on its base or Caddy's are not scanned by any job of a pull request.
- The frontend's licence and advisory findings above need a decision before the `security` job can pass.

## How to check
From a fresh checkout of the branch, with Docker and the pinned tools:

- `mise run e2e`: builds the image, starts the stack, runs the smoke test (one test passes) and removes the stack.
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test:web`.
- A deliberate fault: change `Process: ok` to another text in `e2e/tests/smoke.spec.ts` and run `mise run e2e`: the test fails and the task exits non-zero. Remove `.mergify.yml`'s `check-success = end-to-end`, or the user condition of the workflow: a unit test fails.

To verify on GitHub:
- A pull request with a broken smoke test passes its own checks, enters the queue, fails `end-to-end` on the draft and is not merged.
- On an ordinary pull request the job `end-to-end` shows as skipped, and on the queue's draft it runs.
- The two Mergify options `-check-skipped` and `allow_inplace_checks: false` are accepted by the queue and work as described.
- The `end-to-end` job builds the image and runs the suite on a runner (the image build downloads the translation plugin).

## Verification
- `mise run lint`, `typecheck`: pass. `mise run test:unit`: 574 passed in `scripts/` and 236 in `backend/`. `mise run test:web`: 55 passed. `mise run e2e`: 2 passed (the smoke test, and the stack's proxy address and settings), image built from this branch.
- Seen failing on a deliberate fault: the smoke test with a changed text (Playwright reports the missing text, the task fails); the first run without the zod option (`CSP violation: script-src eval`); `any` and a wrong type in the suite (`noExplicitAny`, `TS2322` from `lint` and `typecheck`); the merge condition removed from `.mergify.yml` and the job condition changed in the workflow (unit tests fail); git hooks fix a format fault and refuse a type error of the suite.
- `mise run scan:dependencies`: fails on the frontend lockfile as in Findings; no finding for `e2e/pnpm-lock.yaml`.
- Red-test gate: the tests were written with the code, not before it; no arbiter verdict.
- Review: three reviewers (correctness, design, risk) in one round; every blocking finding fixed as above; no blocking finding open.
- Not run: `mise run test` and `test:image`, which the change does not touch.
