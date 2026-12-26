# fix(auth): limit the attempts of a re-authentication

- **Task ID:** 2026-12-23-2354Z_none_reauthentication-rate-limit
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 7 on fix/blocked-sender-invitations, base feat/operator-sees-sign-in-methods
- **Feature flag:** none

## Context
Nothing counted the attempts of a re-authentication by password. A stolen session cookie could guess the password without limit, and any account could make the server hash passwords without limit, although this proof protects the data export, the linking of a provider and the deletion of an account or an organization. Every attempt is now counted per account and per client address, right passwords included, before any password is hashed. Over a limit the route answers `429` with `Retry-After`, and `503` when the limiter is unavailable. The defaults are 5 attempts per account and 30 per client address in 15 minutes, by setting. ADR-0085 is amended to list the operation and its keys. The pages do not have a message of their own for this refusal yet and show their general error. References: ADR-0070, ADR-0085, `CASE-AUTH-039`, `CONF-AUTH-050`.

## Decisions made during the work
- To confirm: the defaults, 5 per account and 30 per client address in 15 minutes. These are the limits of a sign-in for one client with one email, and for one client address. Alternative: 10 per account, the sign-in limit of an email from any address, which leaves more room to someone who deletes several organizations in a row.
- To confirm: the attempt is counted after the session is read, since only the session tells the account. A request with no usable session gets its `401`, hashes nothing and is not counted. Alternative: count the client address first, for every request.
- To confirm: the limit per account answers `429` and is the strict one, with no limit on the pair of address and account. Only a holder of one of the account's sessions can use it up. Alternative: a pair limit as at sign-in, which lets a stolen session used from many addresses guess more.
- To confirm: ADR-0085 is amended in place and stays Accepted, because its mechanism and rules stay the same and one operation is added. Alternative: a new record that refers to it.
- To confirm: the re-authentication through a provider is unchanged. It checks no password, and its start is already counted per client address with the sign-ins.

## Findings
- A holder of a stolen session can use up the account's attempts in each window and so keep the person from deleting the account or downloading the export: those pages ask for the password whatever the age of the last proof. Signing out everywhere, which asks for no proof, or a password reset ends that session.

## Open points
- The profile page and the organization's leave and delete forms show "Something went wrong. Try again." on the `429`. A message that says to wait, as for invitations, is needed there; the sign-in page has the same gap. In the organization's forms, a mistyped name with the right password also uses an attempt.
- No test sends a re-authentication to a production process without `APP_RATE_LIMIT_SECRET`; the refusal is in the function shared with sign-in, which has that test.
- The new tests count within one fixed window, so a run that crosses a 15-minute boundary can fail, as the sign-in ones can.
- Conformance does not cover the limit of the client address, for this operation or any other: every case shares one address.

## How to check
- `mise run services:test`, then from `backend/`: `uv run --locked pytest tests/database/test_rate_limit.py tests/database/test_reauthentication.py -m ""`.
- `mise run conformance` runs `CONF-AUTH-050`.

## Verification
- The tests were seen failing before the code, on attempts answered `403` or `204` where `429` or `503` is expected. The arbiter first refused them, because one used the application after a second test client had closed its password hashing; it asked for that one correction and suggested the case of an account with no password. That case was corrected after the code, since it counted the dummy hash twice, and the arbiter approved the change.
- `CONF-AUTH-050` passes, and fails with `204` instead of `429` when the account limit is put out of reach.
- Review: no blocking finding from the behavior, code quality and security reviews. The arbiter had three statements narrowed and one assertion added. It left the pages' message for later and rejected two findings: the address limit in conformance, left out of reach there on purpose, and the amendment of ADR-0085.
- The arbiter ran on Claude Opus 5.6, the model of the three reviewers, and not on its usual one, which was unavailable.
- General review: done, findings in .agent-review/round-1/general-review.md (its four findings are the pages' message, the activity recorded before a `503`, the window boundary and the address limit in conformance)
- Lint, types, the unit, frontend and database tests (1364 in the database job), the schema, conformance (211 cases) and the whole end-to-end suite (24 tests) pass. Last line of the check, run on the branch before this line was added: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan".
- Size: 14 files, 250 lines added and 21 removed, without this report and the generated files.
