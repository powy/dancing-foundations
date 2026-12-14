# feat(backend): answer every API error as problem details with public codes

- **Task ID:** 2026-12-14-2315Z_none_api-errors
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 21 of 24 on build/services-and-roles, base feat/queue-operations
- **Feature flag:** none

## Context
Every error the API produces now has one shape: RFC 9457 problem details with a public code, the parameters that code allows, the fields in error and the request's identifier (ADR-0083, C10). A public code registry (`core/problems.py`) lists each code with its status, its English title and the frozen model of its parameters. Validation errors, HTTP errors of the framework (an unknown route, a method not allowed, a flag that is off), errors raised by route dependencies and any unexpected exception are converted by four handlers, and the responses are built from allow-lists: a submitted value, an exception message or Pydantic's context never reaches the body, and a failure is a generic `500` whose details go to the log only. The error policy of ADR-0091 gets its helpers: `problem(CODE, …)` returns a business outcome from a router, and `ProblemError` is what a dependency raises. The OpenAPI schema replaces FastAPI's default `422`, documents every error response as `application/problem+json`, and lets a route declare the codes it can return with `problem_responses`, each code with the schema of its parameters. A commit the database refuses gives the client a `500` problem, never a `200`, and leaves no row.

## Decisions made during the work
- To confirm: `problem()` and `ProblemError` take the `ProblemCode` object (`problem(REFUND_EXCEEDS_PAYMENT, max_amount_cents=1)`), where ADR-0091's example passes the code's name as a string. A typo in a name is then a type error, not a runtime one. Alternative: the string.
- To confirm: the registry is a module-level tuple, `PROBLEM_CODES`, to which a feature appends its business codes, as for `FLAGS`. Alternative: a registration function called by each feature, which would make the list depend on import order.
- To confirm: a field in error carries its parameters as plain numbers only (`dict[str, int | float]`; a decimal bound is dropped, since money travels as a string), and the schema types that dictionary as such, not per code. The status-level schemas do type each code's parameters. Alternative: one schema per field error code.
- To confirm: a location segment that is not shaped like a field name (letters, digits, `_`, `-`, up to 64 characters) is shown as `*`. A mapping key shaped like a field name is kept, since it cannot be told apart. Alternative: hide every key of a mapping.
- To confirm: a status with no entry in the registry (418, 502) keeps its own number under the generic code of its class (`bad_request` or `internal_error`), so the real status always equals the body's `status`. Alternative: map it to the nearest registered status.
- To confirm: the middleware keeps the request's identifier in the ASGI scope (`scope["state"]["request_id"]`) as well as in the context variable, because the handler of an unexpected exception runs in Starlette's outermost layer, after the middleware reset the variable. The handler adds the `X-Request-ID` header itself for the same reason. Alternative: catch exceptions in an inner middleware.
- To confirm: the `500` of an unexpected exception is logged by the handler (type and frames, never the message, ADR-0050) and the server logs the re-raised exception as well, so a failure appears twice. Alternative: leave the logging to the server.
- To confirm: the body includes `errors: []` and `params: {}` on every problem, so a client reads one shape. Alternative: omit them when empty.
- Not decided here: translating a database constraint violation to `409` (ADR-0069) and `422` for an unknown reference: both belong with `unit_of_work`, which does not exist yet.

## Findings
The handler of `Exception` is registered in Starlette's outermost layer, outside the request-context middleware and the security-headers middleware: its response has neither the identifier header (added by the handler) nor the security headers (already documented in `backend/AGENTS.md`). A flag that is off now answers a body that differs from an unknown route's only by `request_id`; the flag test compares the rest.

## Open points
- The test route for the failing commit writes with a session of its own: the day `unit_of_work` exists, the same test should run through it.
- The check of ADR-0083 that the chosen client generator exposes each code and its parameters with the expected types is not run: no route declares a business error yet, so the generated client is unchanged. The first feature that declares one runs it.
- The test that compares the errors really returned with the errors declared (ADR-0083) needs routes to compare: it comes with the first feature.

## How to check
From a fresh checkout of the branch:
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.
- `mise run test` (it starts the test services): `backend/tests/database/test_commit_failure.py` is the failing commit.
- `mise run generate:client` leaves the client unchanged.
- Break the conversion to see the tests fail: remove `install_problem_handlers(application)` from `create_app`, then run `uv run --locked pytest tests/test_problems.py` from `backend/`.

## Verification
- `mise run lint`: passes. `mise run typecheck`: passes (mypy strict, 76 backend files; `tsc`).
- `mise run test`: 347 passed, the unit tests included (27 in `test_problems.py`, one in `test_commit_failure.py`); `mise run test:unit` passed (268 before the review's additions).
- Seen failing on a deliberate fault: with the handlers not installed, 7 of the first 22 tests of `test_problems.py` fail.
- Red-test gate: tests were written with the code; no separate approval was asked of the arbiter, since no spec or contract was fixed beforehand.
- Review: one independent correctness reviewer, one round. One blocking finding, fixed: the log line of an unexpected error lacked the request identifier (now set again around the log call, with a test reading the JSON line). Fixed too: the descriptions of the declared codes in the schema, a decimal bound sent as a float, no way to give headers to `problem()`, the headers of an exception replacing the body's type, a docstring about hidden keys, and tests for raised parameters and `Retry-After`. No finding left open.
