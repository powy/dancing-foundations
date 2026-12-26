# feat(operations): print the code of a fixed authenticator secret, refused in production

- **Task ID:** 2026-12-24-2022Z_none_operator-conformance-code
- **Spec / slice:** docs/specs/BKO-backoffice.md, slice BKO-S1 (part: the fixed authenticator secret of the conformance settings, refused in production)
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 82 on feat/operator-second-factor-functions, base feat/operator-first-operator-command
- **Feature flag:** none

## Context
An operator of the backoffice proves a second factor at every sign-in (BKO-R3), so the tests of the backoffice, and a developer without a phone, need authenticator codes they can compute (ADR-0116, ADR-0124). This adds the setting `APP_OPERATOR_FIXED_TOTP_SECRET`, a fixed secret, and the command `python -m app.operations operators totp-code`, which prints its current code and needs no database.

The secret is known to all, so a production process refuses to start with it, and so does a process that names no environment or an unknown one. The refusal names the setting, never its value. No switch turns it off.

The conformance stack holds the secret on a service that runs as `development`, started only for a command. `contract/conformance.env` never holds it, since the production processes of the stack read that file.

No operator can enroll yet: nothing but the command uses the secret.

## Decisions made during the work
- To confirm: BKO-D43, where the secret lives. ADR-0124 asks that the suite's target run in production settings and that production refuse this secret, which one process cannot do. The refusal is kept whole and the secret goes to a `development` process of the stack. Alternatives: a variable that lets production accept the secret, one mistake away from a real deployment; the whole suite outside production settings.
- To confirm: `operators create` is unchanged, where ADR-0124 rule 8 says it gives the operator the fixed secret. It writes no factor; the change that accepts an invitation will use the fixed secret in place of a random one. Alternative: write the factor at the creation, before the person proves they hold it, and with an encryption key no setting gives yet.
- To confirm: in production the command exists and refuses, with the exit code 1, where the records say it exists only elsewhere. Alternative: hide it from the parser, which would then depend on the settings.
- To confirm: ADR-0116, ADR-0123, ADR-0124 and the requirements CTR-R21 and CTR-R25 receive a pointer to BKO-D43. Their status does not change.

## What was tried
- The secret of the RFC 6238 vectors as the value of the stack. The secret scan takes it for a real key; a value that is plainly a test one (`TEST` eight times) needs no exception.

## Open points
- The change that adds the first operator route chooses how the suite gets its codes: the fixed secret on a `development` process, which gives up production's checks there (the session cookie, the secrets with no default), or the random secret that enrollment shows, on a production process. With the second, the suite would not need the fixed secret.
- The setting must not be written in `.env`: every process reads it, and the migration, which names no environment, would refuse to run. `docs/operations.md` says so.
- A deployment wrongly set to `development` would accept the secret. `check_configuration` already warns about that environment.

## How to check
- `cd backend && uv run --locked pytest tests/test_settings.py tests/test_operations.py tests/test_commands_contract.py -m "not database"`: the refusal, the code, the command.
- By hand, from the root: `APP_ENVIRONMENT=development APP_OPERATOR_FIXED_TOTP_SECRET=TESTTESTTESTTESTTESTTESTTESTTEST mise exec -- uv run --directory backend python -m app.operations operators totp-code` prints six digits; with `APP_ENVIRONMENT=production` it refuses and names the setting.
- `mise run conformance`: the same on the production image, and the application that does not start.

## Verification
- Red tests first: 27 failed on the unwritten functions, the missing check and the missing service. The arbiter approved them after three changes to markers and text: the header of `contract/conformance.env`, the texts BKO-D43 departs from, the case's identifier on two tests.
- Review: no blocking finding from the behavior, quality and security reviews. General review: done, findings in .agent-review/round-1/general-review.md (one P2). The arbiter accepted every finding as minor, and all are fixed. The P2: the image test accepted any six digits; it now checks the value, computed apart from the code under test. The arbiter did not ask for a case in the shared suite, which runs no command yet.
- The project's check, run on the commit before the one that adds this line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan". It ran lint, types, the unit, frontend (175) and backend tests (1425), the schema, conformance (210 cases, and the command on the production image) and the whole end-to-end suite (24).
- Size: about 360 added lines before this report, of which about 240 are tests.
