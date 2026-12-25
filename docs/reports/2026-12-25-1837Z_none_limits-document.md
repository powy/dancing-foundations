# docs: list every limit of the application in one document

- **Task ID:** 2026-12-25-1837Z_none_limits-document
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 8 of 8 on fix/blocked-sender-invitations, base fix/job-retry-refusal
- **Feature flag:** none

## Context
The limits of the application were spread over the settings, constants in the code and the decision records. `docs/limits.md` now lists those a person, a client of the API or an operator can meet: for whom, the default, what sets it and what happens when it is reached. The storage limits come first and in full. `contract/settings.md` stays the source of what a setting means.

A unit test compares each default with its setting or its constant. It also fails when a setting is neither in the document nor declared as no limit, so a new setting cannot be forgotten. CI now runs the unit tests when that document, or the connection budget, changes alone.

No limit changes. The number of retries of the two tasks that remove files gets a name, with the same value, so that the document can cite it.

References: ADR-0055, ADR-0059, ADR-0085, ADR-0037.

## Decisions made during the work
- To confirm: the capacity and the technical timeouts of a process (connection pool, shutdown, calls to other services, password hashing) are left out, as are the delays that only say how long a table keeps its rows. The document says so and links to where they are. The alternative is to list them too.
- To confirm: a default is written once, as a person reads it (`1 GiB`, `5 attempts in 15 minutes`), and the test turns it into a number. The alternative, the raw value beside a readable one, leaves the readable one unchecked.
- To confirm: `docs/limits.md` and `docs/connection-budget.md` start the unit job of CI. Before, a change to documents alone started no test, so a wrong default could be merged.

## Findings
Limits that look wrong or missing. Each is a proposal; nothing was changed.

- The page of an item takes a description of 2,000 characters, the API 5,000. Proposal: 5,000 in the page.
- An inactive account is deleted 30 days after its warning was queued, even if that email failed. Proposal: count from an email that was sent.
- No limit bounds the size of a JSON request body in the application. Proposal: a limit of its own, or a written requirement on the proxy.
- Nothing bounds the number of items, members or open invitations of an organization, nor the organizations an account joins by invitation. Proposal: decide which ones need a limit before a public opening.
- A data export can be asked again as soon as the previous one ends, without a rate limit, and each may weigh 1 GiB. Proposal: a limit per account and per day.
- The use of a session is recorded every 5 minutes at most, so an idle lifetime of 5 minutes or less ends sessions in use. Proposal: refuse such a value at start.

## Open points
- The test cannot see a constant that is a limit and was never listed: a new one relies on the review. A new setting does not.
- The lengths of an organization's name and of an item's title are also written in the frontend, and only the API's are checked against the document.
- The test reads the table of `contract/settings.md` with a parser of its own, beside the one of `test_settings_contract.py`. They could share one.

## How to check
- `uv run --locked --directory backend pytest tests/test_limits_document.py`, then again after changing a default in `docs/limits.md`: it fails.
- `uv run --locked --directory scripts pytest tests/test_ci_plan.py`

## Verification
- Red tests: the arbiter first refused them, because a table or a setting written in another form was skipped without an error; both cases now fail, and the tests are approved on that condition.
- Deliberate faults, each seen failing: the document absent, a setting's line removed, another default, another window, a constant changed or renamed in Python, one changed in the page, a new setting, a header changed, a setting's default without backticks, a decimal number.
- Reviews: behavior, code quality and security found nothing blocking, only minor inaccuracies. The arbiter judged all the findings it was given minor, and rejected one, the life of the choice about cookies, which nobody can meet yet. The inaccuracies were corrected; what was left is under "Open points".
- General review: done, findings in .agent-review/round-1/general-review.md
- Size: 7 files changed, about 390 added lines with this report; no generated file.
- Full check, on the commit before this line: `ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)`. Backend tests: 1418 passed; frontend: 179; conformance: 215.
