# feat(backend): add the Resend email adapter, chosen by APP_EMAIL_PROVIDER

- **Task ID:** 2026-12-23-0227Z_none_resend-adapter
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 2 on feat/resend-adapter, base main
- **Feature flag:** none

## Context
The production email provider of ADR-0041, Resend, now sits behind the existing `EmailSender` interface, in `core/email_resend/adapter.py`, the one module there that imports httpx. A send is one `POST /emails` carrying the email's identifier as its `Idempotency-Key`, so a retry after a lost answer sends nothing more. Each call has a timeout and the whole send a deadline of three timeouts; a network failure and a `500`, `502`, `503` or `504` are tried three times in all (stamina), then raise `EmailSendError`. A `2xx` is `Delivered`; a `400` or `422` is `Refused`, except a `422` that names our own sender address, which raises. Any other answer raises, and the sending task's backoff retries it before the row ends as failed. `APP_EMAIL_PROVIDER` chooses the adapter (`smtp` by default, so development and tests are unchanged); `resend` needs `APP_EMAIL_RESEND_API_KEY`, checked when the settings load and only then, and an https address in production. The settings are listed in `contract/settings.md`. Webhooks and the provider's message identifier on the outbox row are not part of this change.

## Decisions made during the work
- To confirm: one httpx client per send, not one shared per process (ADR-0065 rule 2).
  The sending task builds its sender on every run and has no lifespan to close a shared client. The cost is a new connection per email, and no `httpx.Limits` of the kind the OIDC adapter sets: the only bound on simultaneous calls (rule 5) is the worker's own concurrency. Alternative: a module-level client closed by the worker's shutdown. Logged in the agent-log.
- To confirm: a `429` is not retried inside the adapter and `Retry-After` is not read (ADR-0065 rule 4).
  The task's own backoff (5 seconds and more, without jitter, so a burst of `429` answers retries together and each uses one of the row's four retries) spaces the retry. Alternative: a custom wait that honors a capped `Retry-After`.
- To confirm: `401`, `403` and `409` raise instead of being `Refused`.
  They are not a verdict on the message: the key, the domain or a key in use, which a person fixes, so the task retries and then fails loudly.
- To confirm: the `Message-ID` header is not sent to Resend, only the `Idempotency-Key`.
  Resend's handling of a caller's `Message-ID` was not verifiable without a real key.
- To confirm: the factory `create_email_sender` imports the adapter inside the function, to avoid an import cycle with the transport's types. Alternative: move the factory to its own module.
- To confirm: in production, `smtp` left as the provider still fails only at the first email, as before; the sender address is not checked against the `noreply@localhost` default.

## Open points
The tests of the adapter use a mock transport and a fake provider on the loopback; the drip case is a handler that sleeps, not a server that sends bytes slowly. The real provider is not called, here or in CI.

## How to check
`uv run --locked --directory backend pytest tests/test_resend_adapter.py tests/test_email_transport.py tests/test_settings_contract.py`, then `mise run lint`, `mise run typecheck` and `mise run test:unit`.

## Verification
The new tests (`tests/test_resend_adapter.py`) cover a send, both refusals, the answers that raise, a bounded retry that succeeds and one that gives up, a network failure, a timeout, the total deadline, a real loopback connection and the settings (missing key, https in production). Lint, types and the full check command of the project pass. The arbiter and two reviewers (correctness and design) read the change; their findings were fixed (the stamina test cap, the `Message-ID` header, the `422` configuration case, the logs, the address check, the retry counts) except the choices listed above as `To confirm`.
