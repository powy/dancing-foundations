# ci: add the non-blocking fuzzing job of the API document

- **Task ID:** 2026-12-22-1151Z_none_api-fuzzing-job
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S9 (the fuzzing job)
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 3 on test/conformance-auth-completion, base test/conformance-process-cases
- **Feature flag:** none

## Context
ADR-0124 (kind C) and CTR-R32 ask for a fuzzing run of the committed API document, separate from the required checks. This adds it: Schemathesis 4.35.3, from its container image, sends generated requests to the production image on the conformance stack (`infra/e2e/fuzzing.yml`, added to that stack) and asserts on every response that it is not a server error and that its status and body are declared by `contract/openapi.json`. The workflow `.github/workflows/fuzzing.yml` runs it every night, on a pull request that changes `contract/` or the fuzzing files, and by hand. It is not a job of `ci.yml`, so the aggregate check never reads it. `mise run fuzz:api` runs it locally and leaves a JUnit report in `fuzzing-reports/`. The run sends the two headers of the CSRF contract and no cookie, so it reaches the operations that need no session and the refusals of those that do.

## Decisions made during the work
- To confirm: the run fails today, on real findings, and the job is left failing rather than muted. A run sends about 2,800 requests to the 48 operations and finds 29 failures, none of them a server error: 19 answers `400` or `404` that the document does not declare for the operation (ST103), and 10 bodies that do not match the declared schema (ST108). The alternative was to exclude those checks to make it green; the contract is a public one, so it is not changed here.
- To confirm: `status_code_conformance` is among the checks, besides the two ADR-0124 names, since `response_schema_conformance` skips a status the operation does not declare and "valid for the document" would then be half checked. It makes the job noisier.
- To confirm: no session is used. ADR-0124 asks for the operations that need no elaborate set-up; the routes under a session are not fuzzed, and the answers they give are `401`. Fuzzing them needs a sign-in driven from the container.
- To confirm: the job fails when it finds something (no `continue-on-error`), so a pull request that touches `contract/` shows a red, non-required check. The alternative was a green job that hides the findings.
- To confirm: the run starts the whole conformance stack (the proxy depends on the second process and the provider's processes) for the sake of `contract/conformance.env`; a lighter stack would need its own proxy configuration.
- To confirm: the image tag is not kept current by Renovate, whose Compose pattern does not match files of `infra/e2e/`; the same is true of the other images there. No pattern is added, which would be a decision of its own.

## Findings
`--url` alone is not enough: without `Origin` and `X-CSRF-Protection: 1` every unsafe request is refused with `403 csrf_failed` before its route runs (`CONF-SESSION-001`), and the first run, which sent neither, fuzzed only the reads. The run's 403 findings of that first version were that refusal, which the document does not declare either.

## Open points
- The 29 findings are for the owner to settle by declaring the answers in the document or by changing the application; the job stays red until then.
- 6 operations mostly rejected the generated data, and 33 operations returned only `401` or `403`: their handlers are barely reached.
- The rate limits of the conformance settings can answer `429` where the document may not declare it.

## How to check
- `mise run test:unit`: the files of the job and the workflow are read by `scripts/tests/test_fuzzing_stack.py`.
- `mise run fuzz:api` (needs Docker and the network): the stack starts, Schemathesis runs for about a minute, and the run ends with its findings and a JUnit report in `fuzzing-reports/`.

## Verification
- `scripts` tests of the fuzzing files, the conformance stack and the CI workflow: passed. `mise run fuzz:api`: ran to its end in about 65 s and reported the findings above (it fails by design while they are open).
- Arbiter, at the red-test gate: changes required on the checks (add the status check, assert it as a set, keep the 600 s question open); done, and the timeout is explicit (1,500 s) while the run takes about a minute.
- Review: the correctness reviewer found that the run sent no CSRF headers, so no write operation was fuzzed (fixed), that the statuses were not checked (fixed), that the workflow did not start on a change of its own files (fixed) and that `down` left the profile's container (fixed). The design reviewer's remarks on duplicated constants, a weak test, an over-wide mount, an unused variable and wrong comments were fixed; Renovate and the heavy stack remain, as listed above.
