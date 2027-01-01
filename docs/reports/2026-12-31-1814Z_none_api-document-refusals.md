# fix(api): declare every refusal the fuzzing run meets

- **Task ID:** 2026-12-31-1814Z_none_api-document-refusals
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 9 of 9 on fix/blocked-sender-invitations, base main
- **Feature flag:** none

## Context
The nightly fuzzing run failed every time, so nobody read it. Its findings were answers the API gives on purpose and `contract/openapi.json` did not declare. The document now declares them, and the run has no such finding left. It can still fail, on some runs, for a fault that was hidden among them and is not corrected here: a sign-in whose email holds a NUL character is answered `500`.

A route with a JSON body declares `400 malformed_json` and `400 bad_request`, the two answers to a body that cannot be read. They are added in one place, where the document is built, so a new route gets them without declaring anything. A route with a `400` of its own declares all of them, told apart by their code. The five routes of an identity provider declare the `404 not_found` they answer while no provider is configured. The operators' document follows the same rule.

The API answers as before: no status, code or body changes. The generated client knows more errors, and on the routes that already declared a `400` its type becomes a union. No check of the fuzzing run is removed or narrowed, and no route is left out.

References: ADR-0083, ADR-0120, ADR-0124, CTR-R32.

## Decisions made during the work
- To confirm: the two refusals are added when the document is built, from the routes FastAPI decodes JSON for. The alternatives were a constant repeated on each route, which a new route forgets, and a rule on the document alone, which would wrongly include the webhook route: it documents a JSON body and reads the raw bytes itself.
- To confirm: `bad_request` is declared for a body that is not UTF-8, because that is the present answer, although the contract may ask for `malformed_json` (see "Findings"). The alternative changes the API's behavior.
- To confirm: the operators' document (`contract/openapi-operator.json`) gets the same declarations, since both are built by one function and both applications answer the same way. The alternative is the public document only.
- To confirm: a future route that declares a `+json` media type is treated as a JSON route, in the document and for the `415` refusal. No route does today. The alternative leaves such a route without its refusals.

- To confirm: the `500` of a NUL character in the email of a sign-in is left as it is and proposed below, since this change alters no answer of the API. The alternative is to correct it here.
- Correction (2027-01-01): the five expired image-scan exceptions are not renewed, since `main` no longer needs them (#312) → `main` is merged into the branch, which brings the updated image packages and js-yaml 4.3.3. The work itself does not change; this report gives the new result of the check.

## Findings
- **A server error, found once the noise was gone.** `POST /api/auth/sign-in` and `POST /api/auth/sign-in/bearer` answer `500` when the email holds a NUL character (`a\u0000@b.org`): PostgreSQL cannot hold it in a text, and the address reaches the query. The server then drops the connection, so the proxy may answer `502` to the next request. Anyone can cause it without an account. Sign-up and the password reset refuse the same address with `422 invalid_format`. Proposal: a separate change that refuses it at sign-in too, with a test.
- `bad_request` comes from FastAPI: any failure to read a JSON body other than a syntax error becomes a plain `400`. Seen on the sign-up route with bytes that are not UTF-8, with 200,000 nested arrays and with an integer of 5,000 digits.
- Proposal: answer `malformed_json`, with its `invalid_json` entry, to a body that is not UTF-8. `CONF-ERR-006` says a body that is not JSON gets that code, and the Rust backend already gives it. The two backends differ, and since both codes are declared, the fuzzing run does not show it. The conformance case belongs to that change. `bad_request` would stay declared, for the other two causes.

## Open points
- A session cookie sent with an `Authorization` header is answered `400 bad_request` on any route (`CONF-SESSION-005`). It is not declared on the routes without a JSON body; the fuzzing run sends no cookie, so it never meets it.
- The opening comment of `conformance/errors/invalid-inputs.ts` says that no route reads a body yet, which is no longer true: the cases `CONF-ERR-003` to `CONF-ERR-008` still lack their rows for bodies.
- The document still leaves out the `415 unsupported_media_type` of a route with a JSON body (`CONF-ERR-008`; three file operations declare one), the `403 csrf_failed` of the public routes that change state, and the `422` of an unknown query parameter on a route that declares no `422` (`CONF-ERR-009`). The `415` could be added in the same place as the two `400`.
- `test_a_body_that_is_not_utf_8_is_a_bad_request_problem` asserts the present answer: the change that answers `malformed_json` instead has to change it.
- The first route with a `+json` body needs `takes_json()` of `tests/test_openapi_contract.py` to recognize that media type, and a test of its `415`.

## How to check
- `mise run fuzz:api` (needs Docker): no undeclared `400` or `404` is reported. A `500` or `502` on a sign-in route is the fault under "Findings". A failing input is kept in `fuzzing-reports/.hypothesis` and sent again by the next runs: set that folder aside for an independent run.
- `uv run --locked --directory backend pytest tests/test_openapi_contract.py tests/test_problems.py`
- `mise run generate:contract`, then `mise run generate:client`: neither changes a file.
- To verify on GitHub: the `fuzzing` workflow starts on the pull request, which changes `contract/`, and reports no undeclared `400` or `404`.

## Verification
- `mise run fuzz:api` before the change: 2,820 requests generated, 38 failures, all of them undeclared `malformed_json` (27 routes) or `not_found` (the 5 provider routes), in 80 s.
- After it, three runs in a row passed, each started without the saved inputs of the ones before: 3,547, 3,619 and 3,582 requests, no failure, in 96, 100 and 103 s of fuzzing (193 s with the image and the stack).
- These are not all the runs. One on an earlier commit of the branch passed (3,328 requests). The first on the final code failed on the `500` and `502` of the sign-in, and the next failed on the same input, which the tool had saved and sent again. Neither reported an undeclared `400` or `404`. So the run is expected to fail now and then until the fault is corrected.
- The fault was then reproduced on a test database: `500` on the two sign-in routes, `422` on sign-up and on the password reset.
- Red tests: the arbiter first refused them and asked for three changes: a new route that declares nothing, a narrower check against declaring too much, and no assertion on the disputed list of errors. It then approved them: 5 failed and 37 passed on the code before the change. The implementation had been started before that verdict. The test of a `+json` route was approved later and seen failing before its correction.
- Reviews: nothing blocking from behavior, code quality or security. The arbiter judged every finding minor. Five were corrected; the conformance case is left to the proposal above; one was rejected, since it would have fixed the disputed answer in a test.
- The four reviews were run again after the merge of `main`: nothing blocking. The arbiter judged every finding minor; those that matter later are under "Open points", and the code is unchanged.
- General review: done, findings in .agent-review/round-1/general-review.md
- Size: about 250 added lines of code, tests and documentation, without this report and the generated files.
- Full check, on the commit before this line, which holds `main` with #312: every job of the fast check passed, `exception-dates` included. That job alone had failed before, since five exceptions of `.trivyignore` had expired on 2026-12-31. Backend tests: 1,873 passed; authentication package: 292; frontend: 273; Rust: 121; conformance: 285; end-to-end smoke test: 7. Left to GitHub's CI, since this branch touches none of their files: the scans of the dependencies and of the image, the image and services tests, the compatibility job and the whole end-to-end suite.
- An earlier run of the same check failed once on a Rust test, `the_process_is_ready_while_the_database_answers`, which allows the database 500 ms to answer, while the machine was running other work. The branch changes nothing in `backend-rust/`, and the test passed in the two runs that followed.
