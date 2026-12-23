# feat(backend): receive webhooks, first for the email provider's delivery events

- **Task ID:** 2026-12-23-0332Z_none_webhook-reception
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 2 on feat/resend-adapter, base feat/resend-adapter
- **Feature flag:** none

## Context
ADR-0066 is built: `POST /api/webhooks/{provider}` receives a provider's events with no session and no CSRF check, the signature of the raw body being the proof. The signature follows the Standard Webhooks scheme (the `svix-` or `webhook-` headers, HMAC-SHA256 of `id.timestamp.body`, five minutes of tolerance each way, several secrets accepted for a rotation, constant-time comparison, and a bound on the signatures a request may offer). A valid event of a processed type is stored in `webhook_events` with its processing task in one transaction, unique per provider and the sender's delivery identifier, so a replayed event writes nothing and is answered `200`. An event type that is not processed is answered `200` and not stored. The route answers `404` for an unknown provider and while the provider's signing secrets (`APP_EMAIL_RESEND_WEBHOOK_SECRETS`) are not set. The first use is the email provider's delivery events: a permanent bounce, a complaint or a suppression marks the address of the account that uses it undeliverable in `email_deliverability` (ADR-0041), the newest event winning, only for an active account, and the mark counts only while the account's address is the one it names. The account's deletion deletes the mark. Both tables are declared in the retention registry; the behavior cases are `CONF-HOOKS-001` to `CONF-HOOKS-007` and `CASE-HOOKS-004` and `CASE-HOOKS-008`.

## Decisions made during the work
- To confirm: the Standard Webhooks signature is written with the standard library in `core/webhook_signature.py`, not with the Svix library the ADR names as the first choice.
  The scheme is a few lines, a new dependency would need its own record, and a test checks the published vector of the Svix documentation so a misreading would fail. Alternative: add the library. Logged in the agent-log.
- To confirm: the deletion of an account locks nothing new; instead an event is applied only to an `active` account, under a share lock on its row, and the mark is deleted after the package has locked and anonymized the account.
  This closes a race in which an event applied during the deletion would keep the deleted person's address. Alternative: a lock taken by the deletion before it deletes the mark.
- To confirm: only the three marking events are stored and processed; `email.delivered`, `email.sent`, delayed and the others are answered `200` and dropped.
  The outbox row's final status needs the provider's message identifier on the row, which the adapter does not store yet. Alternative: store every event for the outbox status now.
- To confirm: an event naming several recipients marks every one of them that is an active account's address.
  The application sends one recipient per email, so such an event does not come from it; Resend's semantics for several recipients were not verified.
- To confirm: the raw content is kept 30 days (`WEBHOOK_EVENT_RETENTION_DAYS`) and listed in the privacy policy's retention line (C06 of `docs/default-content.md`).
  Alternative: a shorter delay. The purge is not built.
- To confirm: the maximum body is 256 KiB, the maximum offered signatures 10 and their header 2 KiB; the processing task is retried 4 times (5, 25, 125, 625 seconds) like the email task.
- To confirm: the column of the sender's identifier is `delivery_id`, the task's argument `event_id` is the row's identifier.

## Findings
A body that is not the expected shape, once signed, is logged (where it failed, never the values) and counted as processed, so the provider does not send it again.

## Open points
Not built, and named in `AGENTS.md`: the outbox row's final status and the provider's message identifier, the profile page's notice and the check-again flow, the list and replay commands, and the scheduled purge of the events. An event that never processed would be kept past 30 days until that purge is written, and its condition (`processed`) must then be settled. A late event for an address that a new account has since taken marks that account; comparing the event's instant with the instant the address was set is a follow-up.

## How to check
`mise run services:test`, then `uv run --locked --directory backend pytest tests/test_webhook_signature.py` and `mise run test` (the database tests of `tests/database/test_webhooks.py` and `test_account_deletion.py`), `mise run conformance`, `mise run lint` and `mise run typecheck`. To see the route work: set `APP_EMAIL_RESEND_WEBHOOK_SECRETS` to a `whsec_` value and send a signed event as `conformance/webhooks/webhooks.test.ts` does.

## Verification
The full check (`ci-check.sh`: unit, database, conformance, end-to-end, image, scans, migrations and the rest) passed on every job; its only failure was the formatting of one conformance file, fixed in the last commit, after which `mise run lint` passes. The unit and database suites hold 30 tests of the signature and the route and 12 database tests of the events, and the end-to-end suite passed.
The arbiter judged the tests at the red-test gate as not yet sufficient (two conformance cases did not reach the storage path, the account deletion was not tested through its task, no known-answer vector, no streamed or re-serialized body case); all four were fixed. The correctness, design and risk reviewers read the change; the arbiter triaged their findings: the unbounded hashing per offered signature and the deletion race were fixed with tests, as were the conformance bodies, the unread exports, the stale docstrings and the column name. Deferred with a note above: the purge, the reused address, the log of refusals, the path prefix, several recipients. Rejected: a retry of an unknown provider row, two queries per recipient, the literal event names.
