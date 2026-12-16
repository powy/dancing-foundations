# feat(contract): make contract/problem-codes.json the source of the code registry, with the validation rules

- **Task ID:** 2026-12-15-1526Z_none_contract-problem-codes
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S4
- **Ticket:** none
- **PR:** none yet · Stack: 29 of 66 on build/services-and-roles, base feat/contract-behavior-cases
- **Feature flag:** none

## Context
`contract/problem-codes.json` is now the public code registry of ADR-0083 as data, edited by hand: for each code its status, problem type, title and the JSON Schema of its parameters, and, in a second section, the codes of one field in error, defined by the constraint. The list is closed. The FastAPI backend's constants are generated from it into `backend/src/app/core/problem_codes.py` by `mise run generate:problem-codes`, and `mise run lint` fails when the file is malformed or the module differs from it. The types the codes are built from moved to `problem_model.py`, so a code is never written by hand in the backend.

Three codes are new (CTR-R9). A body that is not JSON is answered `400` with `malformed_json` and one entry at `["body"]`; a route that reads JSON refuses another media type with `415` and `unsupported_media_type`; a query parameter the route does not declare is answered `422` with an `unknown_parameter` entry at `["query", <name>]`. FastAPI does none of these on its own, so every router is made with `api_router()`, whose route class makes the two refusals before the route runs. `contract/behavior-cases.md` gains twelve `CONF-ERR-` rules (the format, the location, the unordered `errors`, shape errors against constraint errors, the three refusals) and the list of values private to a backend (CTR-R8 to R10, R12).

## Decisions made during the work
- To confirm: the registry has two sections, `codes` (status, type, title, params) and `field_codes` (params only). The spec says validation codes are included; they have no status or title of their own, so they are a separate section.
  The alternative was one list with empty fields for the field codes. `type` is stored in the file but the check requires it to equal `/problems/` plus the code with dashes, since ADR-0083 says it never varies and the backend derives it.
- To confirm: a parameter schema may only be an object with integer or number properties, all required, no other keyword, with a `title` naming its model. This is what the generator can turn into a frozen model and what keeps a submitted value out of a parameter (ADR-0083); a richer schema is refused until a code needs it. A number is generated as `int | float`, so a bound of `10` is sent as `10`.
- To confirm: malformed JSON is a problem code of its own (`malformed_json`, `400`) with the field code `invalid_json` at `["body"]`, as CTR-R10 asks for an entry; the position FastAPI adds to the location is dropped. The unknown query parameter is a field code under `validation_failed`, not a problem code, so that several can be listed in one answer. This changes the answer for a body that is not JSON from `422` to `400`; no route exists yet that a client could call that way.
- To confirm: the two refusals are made by a route class (`ContractRoute`, from `api_router()`, and set on the application's own router), not by a middleware. A middleware would match each route a second time. A test walks the committed document and sends an unknown query parameter to every operation, so a router made with a plain `APIRouter` fails it.
- To confirm: an unknown query parameter is refused before the body is read, and alone: its answer lists the unknown parameters but not the other faults of the request. CTR-R10 asks for every violated constraint of a well-shaped body; an unknown parameter is a shape error of the query, which the rule allows to be sent one at a time.
- To confirm: the test "a listed code is declared by some operation" has two named sets: the seven codes the framework answers on every route (`not_found`, `validation_failed`, `malformed_json`...), and the eight codes of ADR-0083 that no route declares yet (`unauthenticated`, `forbidden`, `conflict`...). No route can return them, so a literal test would fail now. The second set can only shrink: the test fails when a route declares a code still in it.
- To confirm: "a code used in code but not listed" is a scan of `backend/src` for a `ProblemCode` or `FieldErrorCode` written outside the generated module (and `code_for_status`, which reuses the code of a class of status), not a scan of strings. With generated constants the only way to use an unlisted code is to write one.
- To confirm: the `CONF-ERR-` rules are proved by the backend's own tests (marked `CTR-R9`, `CTR-R10`) until the conformance suite exists; the table `conformance/errors/` and the two-way check of `CONF-` titles come with CTR-S5.
- To confirm: `test_request_context.py` sent an undeclared `token` query parameter on purpose, to prove the query is not logged. It is now refused, so the test route declares `token`.
- Recorded in the agent-log as decisions; no ADR is added: the registry as a file is ADR-0083 as amended by CTR-R39, whose text corrections are not part of this slice.

## Open points
- The error status codes `401`, `403`, `409`, `412`, `413`, `428`, `429` and `503` are listed and generated but declared by no operation yet; the first route that returns one declares it with `problem_responses` and removes it from the test's waiting set.
- CTR-R39's note in ADR-0083 ("the registry is `contract/problem-codes.json`") is not made here; it is the spec's own text-corrections task.

## How to check
From a fresh checkout of the branch: `mise run lint` (the registry and the module agree, the list of cases), `mise run typecheck`, `mise run test:unit`. To see the check fail, add a code to `contract/problem-codes.json` without running `mise run generate:problem-codes` and run `mise run lint`; `mise run generate:problem-codes` repairs it. `uv run --directory backend pytest tests/test_problem_registry.py tests/test_problems.py` shows the three refusals and the validation rules.

## Verification
`mise run lint` and `mise run typecheck` pass. `mise run test:unit`: 360 backend tests passed after the one corrected test (85 deselected, database tests) and 703 tests of `scripts/` passed, among them 21 new ones for the registry check and the generator. The backend gained 25 tests in `test_problem_registry.py`. `mise run generate:contract` leaves `contract/openapi.json` unchanged. The database tests were not run: nothing here touches the database. No red-test gate and no review round were run separately, and no arbiter or reviewer was called: the tests were written with the code they check.
