# feat(contract): commit the API document in contract/ and generate the client from it

- **Task ID:** 2026-12-15-0920Z_none_contract-openapi
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S1
- **Ticket:** none
- **PR:** none yet · Stack: 25 of 32 on build/services-and-roles, base feat/email-catalogs
- **Feature flag:** none

## Context
The API document is now a committed file, `contract/openapi.json` (OpenAPI 3.1, keys sorted), written by `mise run generate:contract` from the imported FastAPI application with no database and no open port. The frontend client is generated from that file and no longer from the application: `mise run generate:client` takes the document as its only input. `mise run lint` fails when the document differs from what the code produces, when the client differs from what the document gives, and when `contract/` holds a name outside the list of CTR-R1 or a program. `contract/README.md` says what each file is and which slice writes it, reserves the names of the operator document, `releases/` and the two client packages, and writes the rule for operation identifiers and component names (ADR-0120, CTR-R1 to R5, R7, R33).

Operation identifiers are `<resource>_<action>`, set by hand on each route: `config_get`, `health_liveness`, `health_readiness` (they were `get_public_config`, `get_liveness`, `get_readiness`, so the generated functions and options are renamed, and the health page follows). The function given to FastAPI refuses a route with no identifier, and the backend tests refuse a malformed or repeated identifier and the generator's own components (`-Input`, `-Output`, `HTTPValidationError`, `ValidationError`). A change under `contract/` now runs the jobs of the client (lint, types, unit tests, web) instead of being taken for a plain document, and the generate and freshness code takes a list of documents so a second one is one more entry.

## Decisions made during the work
- To confirm: the client generator `@hey-api/openapi-ts` is kept (CTR-Q11, CTR-D19). Re-check made now: the registry's latest version is still 0.99.0, last modified 2026-09-30, the date the spec names; no abandonment notice, and no replacement was tried. Orval stays the candidate.
- To confirm: the client stays in `frontend/src/lib/api/generated/` (the spec's allowed fallback), since the workspace move is the next item. The `CLIENTS` list in `scripts/src/repo_checks/api_client.py` names the document and the folder, and is the one line the move changes.
- To confirm: the operation identifier pattern is `[a-z]+(_[a-z]+)+` (two or more lowercase parts). The spec gives the two-part form and the examples `items_list` and `auth_sign_in`; a third part is allowed for resources like `account_session_revoke`. The alternative is exactly two parts.
- To confirm: the three existing identifiers are `config_get`, `health_liveness`, `health_readiness`. The existing component names (`Liveness`, `PublicConfig`, `Readiness`) are kept: they carry no suffix and are explicit.
- To confirm: a route kept out of the document (the frontend's files) is exempt from the identifier rule, since it names no operation; every other route without one fails when the application is built, which is stricter than the earlier test that only looked at registered routes.
- To confirm: a change under `contract/` runs lint, typecheck, unit and web, not the image or clean-start jobs. There is no conformance job yet; CTR-R33 asks for it, so it joins `CONTRACT_JOBS` with the suite (CTR-S5).
- To confirm: CTR-R1's "nothing imports backend code" is checked as "no source file (`.py`, `.ts`, `.js`, `.rs`…) lives under `contract/`", since the folder holds data only; the boundary rule for `conformance/` comes with that project. The `req` marker is added to the `scripts` project's pytest markers (ADR-0030) for the tests of this slice.
- To confirm: the spec's header status moved from `draft` to `slices in progress`, because the owner directed the build of CTR-S1 to S7 from this spec; no approval is recorded in the spec. The cautious alternative is to put back `draft`.
- To confirm: the `conformance/` folder shares the rule of `contract/` in the change-detection plan (CTR-R33), with the same jobs; the conformance job joins it with CTR-S5, and the exact-set test of the plan then changes with it.

## Findings
- FastAPI calls the identifier function only for a route that gave no `operation_id`, including routes outside the document; the first version of the function raised for all of them and broke the frontend router, hence the exemption above.
- Tests that add routes to the real application (`test_request_context.py`, `test_flags.py`, the shutdown entry) now give an `operation_id`.
- `tests/database/test_queue_operations.py::test_finished_jobs_are_removed_after_their_delay_and_no_other_job` failed once in a full parallel `mise run test` and passed alone, with and without this change: a timing flake of the queue, unrelated.

## Open points
- The committed document declares the `503` answer of `/readyz` as `application/problem+json`, while the route answers `application/json` with `{"status": "not_ready"}`. This predates the slice (it comes from the problem-document schema helper); it should be settled in the problem-codes slice, before the response check of the conformance suite reads the document.

## How to check
From a fresh checkout of the branch:
- `mise run lint` and `mise run typecheck`; `mise run test:unit`; `mise run test` (services up with `mise run services:test`); `mise run test:web`.
- Change a route's response, then `mise run lint`: it names `contract/openapi.json` as stale; `mise run generate:contract` and `mise run generate:client` fix it.
- `uv run --locked --directory backend pytest tests/test_openapi_contract.py` and `uv run --locked --directory scripts pytest tests/test_contract.py tests/test_ci_plan.py`.
- A file `contract/notes.json`, or a stray edit to a generated client file, makes `mise run lint` fail.

## Verification
- `mise run lint`, `mise run typecheck`: pass. `mise run test:unit`: 315 backend passed; scripts 662 passed. `mise run test:web`: pass. `mise run test`: 399 passed, 1 flaky queue test that passes alone (see Findings).
- Seen failing on deliberate faults: a changed title in `contract/openapi.json` (`changed: contract/openapi.json`, exit 1); an extra `contract/notes.json` (`unexpected: contract/notes.json`, exit 1); a line appended to `sdk.gen.ts` (`changed: sdk.gen.ts`, exit 1); planted routes with no, a malformed and a repeated identifier, and a model used as input and output, in `tests/test_openapi_contract.py`.
- Red-test gate: the tests were written together with the code, so the arbiter's approval came after the fact, on the working tree: the new tests (`test_openapi_contract.py`, `test_contract.py`, the CTR-R33 cases) and the renamed identifier assertions are approved, subject to both test runs passing, which they did.
- Review: three reviewers (correctness, design, risk). Fixed: the identifier check now reads only HTTP methods; component check also refuses `Body_*` and module-qualified names; the folder check is an allow-list of data suffixes; a planted model now shows `-Input` and `-Output`; `conformance/` has its plan rule; comment placement. The arbiter accepted the missing-gate finding (closed by this record) and downgraded the spec-status finding to a `To confirm:` item above.
