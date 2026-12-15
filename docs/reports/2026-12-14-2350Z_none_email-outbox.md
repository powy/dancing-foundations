# feat(backend): send email through an outbox written in the caller's transaction

- **Task ID:** 2026-12-14-2350Z_none_email-outbox
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 23 of 24 on build/services-and-roles, base feat/public-config
- **Feature flag:** none

## Context
Every email the application sends now goes through `queue_email(session, EmailToSend(...))` (ADR-0041). It writes a row of the new `email_outbox` table and the job that sends it on the caller's session, so both commit or roll back with the business change; the job carries only the row's identifier (ADR-0052). A worker task reads the row, closes its transaction, hands the message to an `EmailSender`, then ends the row as `sent` or `failed` and clears its subject and bodies, so no working link stays in the database. A server that cannot be reached is retried four times (5, 25, 125 and 625 seconds); a permanent refusal of the message ends the row at once. In development and in the tests the sender speaks SMTP to the Mailpit of the Compose services (ADR-0020). The task interface gains `register_task`, which parses the arguments into the task's model and tells the body whether its attempt is the last. The retention registry declares the table (30 days after the end of sending). The templates, their catalogs, the production provider's adapter and the purge of old rows are not part of this change.

## Decisions made during the work
- To confirm: the outbox row holds the finished subject and bodies, passed by the caller. Rendering templates with Jinja2 and the `.po` catalogs (ADR-0041, ADR-0076) belong to the next piece of work; the row's shape does not depend on them.
- To confirm: the transport is the standard library's `smtplib` run in a thread with a timeout, not a new library (rule 14), and it uses neither TLS nor sign-in. It is refused in production, where no email can leave until the provider's adapter exists (the task then fails, is retried and ends the row as `failed`). The alternative was an SMTP library such as aiosmtplib, which needs its own record.
- To confirm: the sending task builds its settings and engine for each run and disposes the engine at the end, since no task context exists yet. A shared engine per worker is the alternative once a context does.
- To confirm: four retries with an exponential wait of base 5 seconds (about 13 minutes in all); the last attempt's failure, of any kind, ends the row as `failed` and clears its content. Only a refusal of the message itself (a refused recipient, a 5yz reply to the data) is final at once; a refused connection, greeting, sender or sign-in is retried because it is the server's or the configuration's fault.
- To confirm: a duplicate is accepted in one case, a crash between the mail server's acceptance and the row's update; the retry sends the message again with the same Message-ID (ADR-0052). A failed goodbye after the server took the message is ignored.
- To confirm: recipients are limited to ASCII dot-atom addresses and subjects to one line, so the stored recipient is the address the server receives. Internationalized addresses are refused until they are needed.
- To confirm: the application role has no `DELETE` on the table; the purge adds it with its own task. The new term "email outbox" is added to the glossary.
- To confirm: the development address of Mailpit comes from `mise.toml` (`APP_EMAIL_SMTP_HOST`, `APP_EMAIL_SMTP_PORT`), as the database URLs do, and the tests read Mailpit's ports from `.env.example`.

## Findings
- Pydantic's `pattern` is an unanchored search: an address or subject pattern needs `\A` and `\z`, or a line break passes.
- Procrastinate counts the attempts already made: with `max_attempts=4` the job runs five times, and the fifth is the last. A test pins "last attempt" in the code to the library's own retry decision.

## Open points
- A queued row can still keep its content in two cases the sending task cannot see: the stalled-job sweep ends a job as failed after three starts (below the five runs of this task), and a job aborted at shutdown is final. A periodic reconciliation that ends such rows as `failed` is not built.
- The purge of rows older than the retention delay is not built, so recipients stay until it is; account erasure will have to find the rows by recipient.
- The SMTP timeout applies to each socket operation, not to the whole send; a send that outlasts the shutdown timeout may still finish after its job is aborted, and is then sent again.
- Provider adapter, webhooks and deliverability marks (ADR-0041), the templates and the `.po` check (ADR-0076) follow.

## How to check
From a fresh checkout of the branch: `mise run lint`, `mise run typecheck`, `mise run test` (it starts the test database and Mailpit). The proof is in `backend/tests/database/test_email_delivery.py`: a real worker process and Mailpit's HTTP API show that an email queued in a transaction that rolled back never arrives and a committed one arrives once, and that a mail server that is down leaves the email queued for its retry. To see it by hand: `mise run dev`, then add an email with `queue_email` in a Python shell on the development database and read it at `http://localhost:8025`.

## Verification
`mise run lint` and `mise run typecheck` pass. `mise run test`: 394 passed (the new tests are `test_email_transport.py` with 22 cases, `test_email_outbox.py` with 9 and `test_email_delivery.py` with 2). A deliberate fault, `queue_email` committing the session, made three of them fail (the rollback tests and the Mailpit proof) and was removed. The migration passes the upgrade, downgrade and upgrade test, and the retention test sees the new table. `mise run test:main-on-new-schema` and the end-to-end run were not run. No red-test gate: the tests were written with the code and no spec applies. The review (correctness, design and risk reviewers) found one blocking problem, which both of the first two reported: a missing mail server left the row queued with its content. It is fixed (the sender is created inside the guarded block and any failure of the last attempt ends the row) and covered by a test. Also fixed: a refused sender or connection no longer counts as a final refusal, a failed goodbye no longer turns a delivery into a failure, addresses are stricter, plain SMTP is refused in production, and a queued row must have content. The remaining findings are in the open points above; no second round was run and the arbiter was not consulted.
