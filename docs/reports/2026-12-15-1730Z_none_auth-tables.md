# feat(db): add the authentication tables and their stored formats

- **Task ID:** 2026-12-15-1730Z_none_auth-tables
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 34 of 66 on build/services-and-roles, base feat/auth-migrations
- **Feature flag:** none

## Context
The authentication package's migration series gets its tables: accounts, sign_in_methods, credentials, sessions, auth_tokens, auth_factors (present and unused at first) and the log auth_events, as ADR-0017, ADR-0018, ADR-0070 and ADR-0072 describe them, under the constraint naming convention. Two revisions create them: the first for the six ordinary tables, the second for the log, which follows the rules of ADR-0081: the application role may only read and insert, the database sets the recording date, no foreign key points to or from it, and the only deletion is a purge function fixed at 12 months. Each revision grants the application role exactly the rights its tables need. The tables are named in the package's TABLE_NAMES, so the application's autogeneration leaves them out, and in the retention registry. The schema snapshot is refreshed, and contract/stored-formats.md is written (CTR-R14): identifiers and instants, the email normalization rule with examples, status values, the local sign-in method, the PHC string, the token format (32 random bytes, base64url, stored as a 32-byte SHA-256), the single-use token rule and the first event codes. The test vectors of these formats come with the hashing slice.

## Decisions made during the work
- To confirm: the email normalization rule is trim, Unicode NFC, Unicode lowercase, exactly one `@` with something on each side, and nothing else (no removal of dots or `+tag`, no IDNA). No record gives the rule; ADR-0122 asks for one written rule. The least lossy one was taken. Logged (agent-log, decision).
- To confirm: the local sign-in method has the issuer `local` and, as subject, the account's identifier as text; an anonymized account's address is `deleted-<account id>@invalid`. ADR-0072 asks for a subject that is not the address and for a unique non-routable address, without naming strings. Logged (decision).
- To confirm: columns the records leave to the first migration. `sessions` has `transport`, `aal` (a bigint, since Squawk refuses smaller integers), `last_seen_at`, `reauthenticated_at` (ADR-0070, point 1), `expires_at` and `revoked_at`; the idle expiry is computed, not stored. `auth_tokens` has `purpose` (`sign_up`, `email_change`, `password_reset`), `account_id` (empty exactly for a sign-up), `email`, `language`, `expires_at`, `consumed_at`. `auth_events` follows the columns of `audit_events` (ADR-0077). Event codes `auth.sign_up_completed`, `auth.sign_in_succeeded`, `auth.sign_in_failed`, `auth.sign_out`. Logged (assumption).
- To confirm: `auth_factors.type` has no list of values, so a second factor is added without a migration; its data is a JSONB document.
- To confirm: `accounts` has no `DELETE` right (an account is anonymized, never removed, ADR-0072); `sign_in_methods` has no `UPDATE`.
- To confirm: rate-limit counters (ADR-0085) are not created here; they belong to the rate-limiting item. The vectors file `contract/auth-vectors.json` is not written either: the goals place it with password hashing.
- The first revision of the tables was changed in place after a first commit (the assurance level from smallint to bigint, for Squawk): it was not published.

## Open points
Two needs of ADR-0070 have no column yet: a sign-up through an external provider needs the provider's issuer and subject on the pending token, and the emailed re-authentication code has no purpose value; each is a later revision of the series. The package has no SQLAlchemy models yet; the services of the next items will bring them, and the application's autogeneration filter already covers the case where the application loads them. The purge functions are created but no task calls them yet. `auth_events.recorded_at` is overwritten by a trigger, which the table's owner can disable: the guarantee is against the application role, as ADR-0081 states.

## How to check
From a fresh checkout of the branch, with Docker running:

- `mise run services:test`, then `mise run test`: the migrations upgrade, downgrade and upgrade again over both series, and `backend/tests/database/test_auth_tables.py` checks the constraints, the rights in both directions, the append-only log, the recording date, the purge boundary and the retention entries.
- `mise run check:schema` and `mise run db:check`.
- `BASE=feat/auth-migrations mise run lint:migrations`.
- `mise run lint`, `mise run typecheck`, `mise run test:unit`.

## Verification
`mise run test`: 488 passed. `mise run lint`, `typecheck`, `test:unit` (3 package tests), `check:schema`, `db:check` and `lint:migrations` against the base: green. Review, one round (correctness, risk, and the arbiter on the tests, which were written after the migrations, so there was no red phase). The arbiter asked for an exact purge boundary (rows a minute either side of 12 months), a test of the 10 000-line cap, and column-level rights in the rights comparison: done. The reviewers' findings fixed: the purge fixes its time zone to UTC; a 254-byte limit and a normalization check on both address columns; a check that the local method's subject is the account's identifier; the `MAINTAIN` right in the rights comparison; the full case mapping, a second NFC step, the language format and the "send to the stored address" rule in stored-formats.md; the idle expiry in the sessions' retention entry. Not done: the arbiter's by-hand mutation of the 12-month and 10 000 constants (the tests now sit a minute from the boundary and add 10 001 rows); the function's owner and exact grantees are not compared. No blocking finding is open.
