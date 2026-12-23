# feat(backend): receive webhooks, first for the email provider's delivery events

- **Task ID:** 2026-12-23-0332Z_none_webhook-reception
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 2 on feat/resend-adapter, base feat/resend-adapter
- **Feature flag:** none

## Context
ADR-0066 is built: `POST /api/webhooks/{provider}` receives a provider's events with no session and no CSRF check, the signature of the raw body being the proof. The signature follows the Standard Webhooks scheme (the `svix-` or `webhook-` headers, HMAC-SHA256 of `id.timestamp.body`, five minutes of tolerance each way, several secrets accepted for a rotation, constant-time comparison, and a bound on the signatures a request may offer). A valid event of a processed type is stored in `webhook_events` with its processing task in one transaction, unique per provider and the sender's delivery identifier, so a replayed event writes nothing and is answered `200`. An event type that is not processed is answered `200` and not stored. The route answers `404` for an unknown provider and while the provider's signing secrets (`APP_EMAIL_RESEND_WEBHOOK_SECRETS`) are not set. The first use is the email provider's delivery events: a permanent bounce, a complaint or a suppression marks the address of the account that uses it undeliverable in `email_deliverability` (ADR-0041), the newest event winning, only for an active account, and the mark counts only while the account's address is the one it names. The account's deletion deletes the mark, and a daily task removes a mark whose address its account no longer has. An event is purged 30 days after its reception, once it is processed or no job can still process it (ADR-0079). Both tables are declared in the retention registry; the behavior cases are `CONF-HOOKS-001` to `CONF-HOOKS-007` and `CASE-HOOKS-004` and `CASE-HOOKS-008`.

## Decisions made during the work
- To confirm: the Standard Webhooks signature is written with the standard library in `core/webhook_signature.py`, not with the Svix library ADR-0066 names as the first choice; ADR-0217, proposed, amends that rule.
  The scheme is a few lines, the library would be a new runtime dependency, and a test checks the published vector of the Svix documentation so a misreading would fail. Alternative: add the library and withdraw the record.
- To confirm: the deletion of an account locks nothing new; instead an event is applied only to an `active` account, under a share lock on its row, and the mark is deleted after the package has locked and anonymized the account.
  This closes a race in which an event applied during the deletion would keep the deleted person's address. Alternative: a lock taken by the deletion before it deletes the mark.
- To confirm: only the three marking events are stored and processed; `email.delivered`, `email.sent`, delayed and the others are answered `200` and dropped.
  The outbox row's final status needs the provider's message identifier on the row, which the adapter does not store yet. Alternative: store every event for the outbox status now.
- To confirm: an event naming several recipients marks every one of them that is an active account's address.
  The application sends one recipient per email, so such an event does not come from it; Resend's semantics for several recipients were not verified.
- To confirm: the raw content is kept 30 days (`WEBHOOK_EVENT_RETENTION_DAYS`) and listed in the privacy policy's retention line (C06 of `docs/default-content.md`).
  Alternative: a shorter delay.
- To confirm: the purge also takes an event never processed, when its job failed for good, was canceled or aborted, or is gone; it keeps one whose job can still run.
  ADR-0079 says "processed, or definitively failed and reported to operations": a failed job shows in `python -m app.diagnostics`, and the last attempt logs an error with the event's identifier. Reading the job's status also covers a job the stalled-job sweep ended. Alternative: a `failed_at` column, which misses that sweep and needs a migration.
- To confirm: a mark of a former address is removed by a daily task, as ADR-0079 asks, and never blocks a mark of the current address, whatever their instants.
- To confirm: the API document declares the route's body as any JSON object, since each provider has its own shape.
- Correction (2026-12-23): keep the work, merge `main`, run the four reviews and the arbiter, then one round of fixes → `main` is merged, with both sides kept in the lists of what is built and this branch's migration placed after the newest of `main`; `main` now requires a scheduled purge for every table with a delay, so the purge of the events was added; the fixes of the reviews are under Verification.
- To confirm: the maximum body is 256 KiB, the maximum offered signatures 10 and their header 2 KiB; the processing task is retried 4 times (5, 25, 125, 625 seconds) like the email task.
- To confirm: the column of the sender's identifier is `delivery_id`, the task's argument `event_id` is the row's identifier.

## Findings
A body that is not the expected shape, once signed, is logged (where it failed, never the values) and counted as processed, so the provider does not send it again.

## Open points
Not built, and named in `AGENTS.md`: the outbox row's final status and the provider's message identifier, the profile page's notice and the check-again flow, the list and replay commands. A processing job that ends canceled or aborted is not counted as failed by the diagnostics; a check of the events left without a job belongs with the list and replay commands. The privacy page's text does not state the 30 days of C06 yet. The exemption of the session guard for `/api/webhooks/`, like the one of signed storage, compares the path without removing a `root_path`: under a mounted prefix the route would answer `403`; nothing configures one. A refused signature is logged at each request, with no limit of its own.
Two points of the email adapter, on the branch below this one: `python -m app.check_configuration` asks for `APP_EMAIL_SMTP_HOST` even when Resend is chosen, and the adapter does not use the `Retry-After` of a `429`.
A late event for an address that a new account has since taken marks that account; comparing the event's instant with the instant the address was set is a follow-up.

## How to check
`mise run services:test`, then `uv run --locked --directory backend pytest tests/test_webhook_signature.py` and `mise run test` (the database tests of `tests/database/test_webhooks.py` and `test_account_deletion.py`), `mise run conformance`, `mise run lint` and `mise run typecheck`. To see the route work: set `APP_EMAIL_RESEND_WEBHOOK_SECRETS` to a `whsec_` value and send a signed event as `conformance/webhooks/webhooks.test.ts` does.

## Verification
The project's check (`ci-check.sh`) on the last commit of code: `ci-check: every job of the fast check passed; left to GitHub's CI: image`. In it: 1,426 backend and 191 authentication tests, 740 backend and 765 repository unit tests, 175 frontend tests, 216 conformance and 24 end-to-end tests, and 1,129 tests of the base's code on the new schema. `CONF-AUTH-013`, which had failed once under load, passed. Only this report changed after it.
Size against the base with `main` merged into it, without the generated client, API document and schema: 45 files, about 1,950 lines added, a third of them tests; the route, the task, their first use and the purges are one behavior that nothing could observe in parts.

Tests: the arbiter approved the tests of the reception after four gaps were closed (two conformance cases that did not reach the storage path, the account deletion through its task, a known-answer vector, a body sent in parts), then the test of the purge. It first refused the tests of the review's fixes, since a purge that looked at the whole job table instead of the event's own job would have passed them; the case was added and it approved them.

Reviews, on the branch with `main` merged: behavior, code quality and security, and the general review by another model (`General review: done, findings in .agent-review/round-1/general-review.md`; it compared with `main`, so it also read the email adapter). The arbiter triaged every finding in one pass.
- Accepted as blocking and fixed: an event whose processing failed for good was never purged; a mark of a former address was never purged; the signature written with the standard library had no decision record (ADR-0217).
- Minor and fixed: a newer mark of a former address blocked one for the current address; an unknown provider with a long name was answered `422`; the body was decoded twice and not declared in the API document; the stored job and the worker's registration were not tested; one test's name and `CONF-AUTH-022` were wrong; the secrets' check, an exhaustive `match`, names, the glossary and the secret scan's exceptions.
- Rejected: `undeliverable_mark` as unused code (it holds the rule of ADR-0041, and `CASE-HOOKS-008` tests it); the two points of the email adapter, which are not of this change (Open points).
- Left: two result fields only tests read, and the clock read by the processing step.

A second, narrower review by the behavior and security reviewers, of the fixes only since they delete data, found nothing blocking; its two minor points (the worker's registration, a last attempt that is aborted) are fixed.
