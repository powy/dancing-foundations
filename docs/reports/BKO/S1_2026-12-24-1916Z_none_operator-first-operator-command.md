# feat(operations): create the operator tables and the first operator from the command line

- **Task ID:** 2026-12-24-1916Z_none_operator-first-operator-command
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: the operator tables and the command that creates an operator)
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 82 on feat/operator-second-factor-functions, base feat/operator-second-factor-functions
- **Feature flag:** none

## Context
The backoffice's operators are an identity of their own, tied to no account (ADR-0116), and nobody can invite the first one from the backoffice (BKO-R4). This adds the five operator tables, with the rights of the application role and their purges, and the command `python -m app.operations operators create`.

The command writes, in one transaction, an operator with the status `invited`, their invitation, the email that carries the link and an audit event. Accepting an invitation will take two secrets that reach the person by two ways (BKO-R7): the link, only in the email, and an enrollment code, only in the answer of the command, once. Only their hashes are stored. The same address a second time, or two runs at once, creates one operator and refuses the other run.

Nothing accepts an invitation yet: the page, the sign-in and the command that resets an operator are separate changes. No route is added.

## Decisions made during the work
- To confirm: BKO-D42, which records what the tables and the command settle. Its two differences from ADR-0116 and the choices that are costly to change later:
  - The audit code is `ops.operator_invited`, in the form of the six codes already written, where ADR-0116 and the spec write `ops.operator.*`. The log is append-only: a rename is free only before the first event.
  - An expired operator session is purged one day after its expiry, where ADR-0116 says at expiry. The purge is daily and the registry counts whole days; a session is refused from its expiry in any case.
  - The ten recovery codes are one row that holds the hashes not used yet. Alternative: one row per code.
- To confirm: the command invites any operator with any role, not only the first. Alternative: refuse once an operator exists, which leaves no way in when the first invitation is lost.
- To confirm: an address that is already an operator's is refused with the exit code 1, whatever the operator's status. Alternative: succeed without doing anything, which would hide that no new invitation left.
- To confirm: the setting `APP_BACKOFFICE_URL`, which no record names, and the link `<address>/invite#token=…`. Unset, the command refuses. The configuration check asks for `https` and for another host name than the public one in production.
- To confirm: BKO-Q23, how long to keep the row of an invited operator who never accepts. Nothing removes it yet. Recommended: delete it when its last invitation is purged.
- To confirm: the application role gets only the rights the code uses so far, in a revision that holds nothing else: none on the password hashes and the factors. Each later change adds its own. Alternative: grant now what the sign-in will need.
- To confirm: the spec is still a draft and ADR-0114, ADR-0116 and ADR-0117 are still Proposed; the change follows them and changes no status.
- The enrollment code has the form and the hash of a recovery code, so the contract holds one format. It expires with the link after 24 hours.
- A preview (`--dry-run`) shows no code: the one it made was rolled back.

## Findings
- The check of `APP_PUBLIC_URL` accepted a port that is not a number. The two addresses share the check, so both now refuse it at the start.
- An address with bytes that are not UTF-8 raised an error in the authentication package in place of a refusal. It is fixed there, which also covers `accounts find`.

## Open points
- No email leaves in production until the adapter of an email provider exists. The command would reserve the address and the link would never arrive: `docs/operations.md` says not to run it there yet.
- Until `operators reset` exists, an operator whose invitation expired or whose code was lost cannot be invited again with the same address. The same holds when the connection to the database is lost during the commit, which the command reports as a database not reachable.
- The choice of `--language` is written twice, here and in `accounts start-deletion`; to share when a third command needs it.

## How to check
- `mise run services:test`, then `mise exec -- uv run --directory backend pytest -m database tests/database/test_operators.py`: the rights, the constraints, the command, two runs at once, the preview, the purges.
- `uv run --directory backend pytest tests/test_operator_invitations.py tests/test_operations.py`: the email, the plan, the arguments.
- By hand, after `mise run migrate` and with `mise run dev` running: `APP_ENVIRONMENT=development APP_BACKOFFICE_URL=http://localhost:5174 mise exec -- uv run --directory backend python -m app.operations operators create --email lea@example.org --name Léa --role lead --operator ana.martin --reason "first operator"`. The email is in Mailpit; the link opens nothing yet.

## Verification
- Red tests first. The arbiter asked for five changes before approving: a preview of an address already used, the normalized address held by the database, the language asked for, the configuration check in the contract, and BKO-D42. The tests then failed on the unwritten functions; those of the tables, the constraints and the rights passed, since the tables were part of the contract.
- The whole backend suite ran before the review: 1396 passed and 7 failed, all seven on the name of the last migration written in the tests. After the correction the three files concerned passed (42).
- After the corrections of the review: the tests of the files touched (172 in the backend, 253 in the authentication package), lint, types and import contracts pass. Squawk finds nothing in the two migrations, and the schema snapshot is reproducible.
- The command by hand: only a preview was tried, on a development database without these tables. It printed the plan with the masked address and refused with the exit code 1. The complete run, from the command line to the stored rows, is in the tests, on a real database; the email was not looked at in Mailpit.
- Review: no blocking finding from the behavior, quality and security reviews. General review: done, findings in .agent-review/round-1/general-review.md (one P1, three P2). The arbiter judged none of them blocking. The P1, the missing email adapter in production, is a gap of every email and became a warning in the guide. The others are fixed: the public host name refused by the configuration check, the malformed port, the plan that showed part of a text that is no address. It rejected removing `hash_enrollment_code`, the reading half of the stored format, which nothing calls yet.
- Size: about 1900 added lines without the schema snapshot, well over 400: about 710 are tests, 250 the two migrations and 200 the models. The tables come in one change because the contract compares them as one schema.
