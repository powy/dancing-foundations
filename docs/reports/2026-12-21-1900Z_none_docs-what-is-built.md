# docs: correct what the documents call not built and the contract spec's slice statuses

- **Task ID:** 2026-12-21-1900Z_none_docs-what-is-built
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, statuses of its slice table
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 1 on docs/what-is-built, base main
- **Feature flag:** none

## Context
The paragraph "What is built, and what is not" of the root `AGENTS.md` is now one line per area (file storage, items, audit, accounts, organizations, the authentication package, and the flag and tasks), and each "not built" it keeps was checked against the code. The items' edit, sorting, `Idempotency-Key` and pages are built, and `backend/AGENTS.md` still said otherwise: its items paragraph now describes the `PATCH` under `ETag` and `If-Match`, the three sorts, the creation's `Idempotency-Key` and the `UPDATE` grant on the edited columns, and its organizations line says the idempotency table exists. In the contract spec, CTR-S1 to S7 (#88, #90 to #95) and CTR-S11 (#153) are set to merged with their pull request; CTR-S8, CTR-S9 and CTR-S10 (#144) are in progress, with what each still lacks. No code changes.

## Decisions made during the work
- To confirm: CTR-S8, CTR-S9 and CTR-S10 are "in progress", not merged and not todo.
  Their files exist on `main` (stored formats, vectors, the sign-up cases, the Argon2 benchmark, the HTTP security cases, the consumer project) but came inside other pull requests; the missing parts are listed in the cell. Alternatives: todo (hides what exists), merged (false). Logged in the agent-log.
- To confirm: "in progress" is not in the spec template's status vocabulary (todo, tests approved, in review, merged); I used it for the three partly merged slices rather than a false value.
- To confirm: CTR-S10 and CTR-S11 name the pull request of their linked report (#144, #153), since their cases landed with those organization and item pull requests. CTR-S10 is "in progress": the generic test that every declared error status is a problem document with a listed code does not exist.
- Correction (2026-12-21): the user's remark said to run the reviewers and the arbiter for real and the full check on the final commit → no content change asked; the reviews ran and their findings were applied (see Verification).

## Findings
Each remaining "not built" was checked by a search of the code, on 2026-12-21:
- S3 settings: `grep -n -i s3 backend/src/app/core/config.py` finds nothing; only the storage directory and signing secret exist.
- Orphan-deleting command: `grep -rn -i orphan backend/src/app` finds only the reconciliation's count in `platform/files/tasks.py`.
- Health report count: `core/health.py` and `core/readiness.py` hold no mention of the reconciliation.
- Audit codes: `platform/audit/registry.py` lists organization, membership and account-deletion codes only, none for exports, operations, or an invitation's resending or revocation; `grep -rn purge backend/src/app` finds no purge of `audit_events` or `auth_events`.
- Data export, deletion failure event, inactive accounts: no match for `export` outside `core/config.py`, `core/retention.py` and files.
- Organizations: the routes of `platform/organizations/routes.py` and `invitation_routes.py` hold no list of members or invitations; `grep -ril idempotency backend/src/app/platform/organizations` finds nothing; `grep -rn "last member" backend/src/app` finds nothing; `frontend/src/routes` has no invitation or members page.
- Authentication: `packages/auth/src/foundation_auth/oidc.py` holds sign-in and re-authentication only; no linking, no email-code re-authentication.
- `conformance/process/` does not exist.

## Open points
Other stale sentences of `backend/AGENTS.md` that the review found and this change leaves: "`httpx` is not instrumented yet" (the OIDC adapter uses it), "no retry policy exists yet" (line 46), the `platform/files/` entry that omits its routes and tasks, and `CONF-ITEMS-007` used twice in `conformance/items/items.test.ts`.
Minor gaps left: the root `AGENTS.md` says the authentication package has seven tables where its "Where things are" entry counts nine; that entry still says "So far it holds"; `platform/idempotency/` has no entry of its own in `backend/AGENTS.md`; the gaps of `platform/email` (provider adapter, webhooks, purge) are only in `backend/AGENTS.md`.
Fixed by the branch review (2026-12-23): the nine tables of the authentication package in both places of the root `AGENTS.md`, its "So far it holds" entry, and the `httpx` sentence of `backend/AGENTS.md`.
`frontend/AGENTS.md` was checked and its not-built statements (leaving, deleting, members and the main page) still hold.

## How to check
From the branch, `git diff main --stat` shows three documents and this report. Run the searches under "Findings" from the repository root and compare with the lines of `AGENTS.md`; then `mise run lint`, `mise run typecheck` and `mise run test:unit`.

## Verification
The project's full check command (`ci-check.sh`: lint, typecheck, tests and the slow suites) ran on the final commit. Review: the correctness and design reviewers ran, then the arbiter triaged their findings. Fixed: CTR-S10 is "in progress" (its generic test of declared error statuses is not built), CTR-S9 links its two reports, the opening of `backend/AGENTS.md` says it lists gaps, and its items permissions name `item.update`. Left as minor: the status "in progress" outside the template's list (listed above for confirmation), and the stale sentences named under "Open points".
