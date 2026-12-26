# fix(auth): limit the email change requests

- **Task ID:** 2026-12-24-0056Z_none_email-change-rate-limit
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 4 of 7 on fix/blocked-sender-invitations, base fix/reauthentication-rate-limit
- **Feature flag:** none

## Context
Nothing counted the email change requests, and each one sends two emails, one of them to an address the account chooses: a signed-in account could fill someone else's mailbox from the application. Requests are now counted per account and per new address, before anything is stored. Over the account's limit the route answers `429` with `Retry-After`. Over the limit of the new address it gives the usual `202` and sends nothing, so the answer does not tell what others asked for that address. When the limiter is unavailable it answers `503`. The defaults are 5 requests per account and 3 per new address in one hour, by setting. ADR-0085 is amended to list the operation and its keys. The profile page does not have a message of its own for the `429` yet and shows its general error. References: ADR-0085, `CASE-AUTH-051`, `CONF-AUTH-052`.

## Decisions made during the work
- To confirm: the defaults, 5 per account and 3 per new address in one hour. The address limit and the window are those of an email at sign-up and at password reset. Alternative: a higher account limit, which leaves more room to someone who mistypes the address several times.
- To confirm: the client address is not counted, unlike for the other limited operations. Only a signed-in account with a recent proof of identity can ask, so the account takes the place of the client address: it is counted first, and over its limit no row is written for the new address. Alternative: a third limit, per client address, against many accounts used from one place.
- To confirm: a request is counted once its session, its proof and its fields are accepted. A mistyped address that is refused with `422` uses nothing up. An address that has an account is counted like any other.
- To confirm: the limit of the new address may not exceed the account's, checked at start-up. Above it, one account alone could never reach the limit of an address.
- To confirm: ADR-0085 is amended in place and stays Accepted, because its mechanism and rules stay the same and one operation is added. Alternative: a new record that refers to it.
- The authentication package has a policy type of its own for this operation, and the type checks refuse it where a policy per client address is expected. Making the client address optional in the existing policy was the alternative; it would have let an operation forget that limit.

## Findings
- The answer over the limit of a new address is the usual one, but the notice to the account's current address is not sent either. An account can therefore notice that an address is taken or was asked for several times, without knowing which. The missing notice already told a taken address from a free one; the account limit now bounds how many addresses can be tried.
- One account can use up the limit of an address, and another person asking for that address then gets `202` and no email until the window ends. Sign-up and password reset have the same effect.
- The conformance case of the sign-in limit (`CONF-AUTH-013`) failed once: its first attempt started 0.1 second before the end of a window of 60 seconds and the others came after it. Every conformance case that expects a `429` now waits for a fresh window, with the helper the case of two processes already had. The arbiter approved this change of the tests, which touches no assertion.

## Open points
- The profile page shows "Something went wrong. Try again." on this `429`, as it does on the one of a re-authentication. Both need a message that says to wait, as the invitations have.
- The session and its proof are read before the count and are not checked again when the link is written, so a session ended in between still gets its link. This was already so between the reading and the writing, and it holds for the other sensitive account routes: they need one common check in the block that writes.
- The database tests count within one fixed window, so a run that crosses the hour can fail, as those of the other limits can.
- The database tests have one helper that reads the counters of a re-authentication and one for an email change; a single one taking the operation would do.

## How to check
- `mise run services:test`, then from `backend/`: `uv run --locked pytest tests/database/test_rate_limit.py tests/database/test_email_change.py -m ""`.
- `mise run conformance` runs `CONF-AUTH-052`.

## Verification
- The tests were seen failing before the code, on requests answered `202` where `429` or `503` is expected and on emails queued over the limit. The arbiter approved them and suggested two more, added before the code: a production with no secret, and a request whose own transaction fails after the count.
- `CONF-AUTH-052` passes. With both limits put out of reach, its two cases fail: three emails arrive instead of two, and `202` is answered instead of `429`.
- Review: no blocking finding from the behavior, code quality and security reviews. The arbiter had six comments and contract statements corrected, among them `CASE-AUTH-013`, which did not say that the request is under its limits. It left the open points above for later and rejected one finding: that a later email does not prove an earlier one was never sent, since the database test reads the queue itself.
- General review: done, findings in .agent-review/round-1/general-review.md
- One frontend test of the members page failed once while several suites ran at the same time on the machine; run alone, its file passes (23 tests), and so does the whole suite in the full check.
- Lint, types, the unit, frontend and database tests (1374 in the database job), the schema, conformance (213 cases) and the end-to-end smoke test (5 tests) pass. Last line of the check, run on the branch before this line was added: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)".
- Size: 18 files, 459 lines added and 52 removed, without this report and the generated files; about 300 of the added lines are tests.
