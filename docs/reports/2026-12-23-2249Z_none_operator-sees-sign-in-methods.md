# feat(accounts): show the operator an account's sign-in methods

- **Task ID:** 2026-12-23-2249Z_none_operator-sees-sign-in-methods
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 7 on fix/blocked-sender-invitations, base fix/blocked-sender-invitations
- **Feature flag:** none

## Context
An attacker who linked an identity provider of their own to an account signs in again once the account is unblocked, and nothing showed the operator that provider. `accounts find` now lists the sign-in methods that can be used: the password, and each linked provider by its issuer, never by the subject. The operations guide says to check them with the person before unblocking, and to keep the account blocked and escalate when one is unknown, since no command removes a provider. Two misleading statements about jobs are corrected with it: `jobs retry` answers `queued again` where it said `retry done`, and the guide no longer says to retry a failed email, whose content is erased when the failure is recorded. References: ADR-0041, ADR-0070, ADR-0074.

## Decisions made during the work
- To confirm: with `--json`, each method has the `kind` and `issuer` of `GET /api/account/sign-in-methods`, without the method's identifier. Alternative: the issuers alone, as a list of texts.
- To confirm: a password that was never set is not listed, as on the account's own page, because both use the package's `read_account_view`. Alternative: list it as not usable.
- To confirm: the `result` text of `jobs retry` changes in the JSON answer too, from `retry done` to `queued again`; a script that compares it must follow. Alternative: change the line for a person only.
- To confirm: no behavior case and no change to `contract/commands.md`: `python -m app.operations` is this backend's own catalog, which that file leaves to `docs/operations.md`. Alternative: a `CASE-AUTH` case for the operator's reading.

## Findings
- An account can have two accounts of the same provider linked, since only the pair of issuer and subject is unique. The issuer is then listed twice, and the guide says what that means.
- A job of `platform.email.send` can end as failed with its email still waiting and its content intact, when its worker died or its result could not be recorded. A retry then does send it: the guide gives this exception.

## Open points
- The issuer does not say whose account it is at the provider: an attacker's account at a provider the person also uses shows only as one more line. The date of the linking (`sign_in_methods.created_at`) would help the operator and is not shown.
- A linking already under way when the block runs is not serialized with it: `record_oidc_link` reads the account without a lock, so its method can be committed just after the block. The window is one short transaction, and the guide's check comes later, before the unblock. Locking the account's row in that function, before the session is written, would close it.
- `jobs retry` still accepts the job of a failed email whose content is erased.

## How to check
- `mise run services:test`, then from `backend/`: `uv run --locked pytest tests/database/test_operations_cli.py tests/test_operations.py tests/test_commands_contract.py -m ""`.
- By hand, in development: `uv run --directory backend python -m app.operations accounts find --email demo@example.org` prints `sign-in methods: password` under the account; `--json`, before `accounts`, gives `sign_in_methods`.

## Verification
- The tests were seen failing before the code, on the missing `sign_in_methods` and on `retry done`. The arbiter first refused them, because one stored a password hash the database rejects and so failed for the wrong reason; it approved them once corrected. Its suggestion of an account with both a password and providers was added.
- Review: no blocking finding from the behavior, code quality and security reviews. The arbiter ruled four findings minor, all corrected: the exception for a failed email's job, the name and guards of the function that reads the summary, the help of two commands, and a wrong attribution to ADR-0074. It ruled the linking under way out of scope: it is the second open point.
- General review: done, findings in .agent-review/round-1/general-review.md (its two findings are the linking under way and the failed email's job)
- Lint, types, the unit, frontend and database tests, the schema, conformance and the end-to-end smoke test pass (1355 tests in the database job). Last line of the check, run on the branch before this line was added: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)".
- Size: 6 files, 151 lines added and 32 removed, without this report.
