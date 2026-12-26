# Settings and logs

What a backend reads from its environment and what it writes to its logs (ADR-0123, spec [CTR](../docs/specs/CTR-backend-neutral-contract.md), CTR-R19 and CTR-R20). Every backend reads the same variables with the same names, types and defaults, and the conformance stack starts each from the same environment file. A backend's tests compare this file with its settings, in both directions: a variable read and not listed fails, and so does a variable listed and not read.

A shared setting never carries a framework word (no `UVICORN_`, `FASTAPI_`, `SQLALCHEMY_`, and the like). A setting that only one backend reads, such as a pool option of its own, starts with the name of that backend. None exists yet.

## Environment variables

Types: `text`; `integer` (a whole number, bounds in the meaning); `number` (a decimal, seconds when the name ends in `_SECONDS`); `boolean` (`true`, `false`, `1` or `0`); `list` (comma-separated, spaces around a piece ignored); `path`; `url` (holds a credential, so never logged or copied to an error); `enum` (one of the words in the meaning). A default of `none` means the variable is unset by default and the feature needs it, or does without it, as the meaning says. A variable that is set and invalid stops the process at start, and the message names the variable, never its value.

| Name | Type | Default | Meaning |
| --- | --- | --- | --- |
| `APP_ENVIRONMENT` | enum | `production` | `development`, `test` or `production`. A process with no configuration is a production one. |
| `APP_DATABASE_URL` | url | `none` | The application role's connection to the database. Needed to serve requests, not to import the application. |
| `APP_MIGRATION_DATABASE_URL` | url | `none` | The owner role's connection, held only by the migration step. |
| `APP_DATABASE_APPLICATION_ROLE` | text | `none` | The role the migrations grant rights to. |
| `APP_DATABASE_POOL_SIZE` | integer | `10` | Connections kept in the pool; at least 1. |
| `APP_DATABASE_MAX_OVERFLOW` | integer | `5` | Connections allowed above the pool size; 0 or more. |
| `APP_DATABASE_POOL_TIMEOUT_SECONDS` | number | `5.0` | How long a request waits for a connection before it fails; above 0. |
| `APP_DATABASE_POOL_RECYCLE_SECONDS` | integer | `1800` | A connection older than this is replaced; at least 1. |
| `APP_READINESS_TIMEOUT_SECONDS` | number | `1.5` | How long the readiness probe waits for the database; above 0. |
| `APP_HOST` | text | `127.0.0.1` | The address the process listens on. |
| `APP_PORT` | integer | `8000` | The port the process listens on; at least 1. |
| `APP_TRUSTED_PROXY_ADDRESSES` | text | `127.0.0.1,::1` | The addresses whose proxy headers are trusted, comma-separated. |
| `APP_KEEP_ALIVE_TIMEOUT_SECONDS` | integer | `5` | How long an idle connection stays open; shorter than the proxy's own timeout. |
| `APP_SHUTDOWN_DRAIN_SECONDS` | number | `5.0` | After the stop signal, how long readiness fails before connections are refused; 0 or more. |
| `APP_SHUTDOWN_TIMEOUT_SECONDS` | integer | `15` | How long requests in progress, and running jobs, have to finish; at least 1. |
| `APP_PLATFORM_GRACE_PERIOD_SECONDS` | integer | `30` | The platform's grace period; the drain plus the timeout must stay below it. |
| `ENABLED_LOCALES` | list | `en` | The languages offered: distinct codes such as `en` or `fr-CA`, at least one. The frontend's build reads it too. |
| `APP_EMAIL_SMTP_HOST` | text | `none` | The mail server. Unset, no email can be sent: the sending job fails and is retried. |
| `APP_EMAIL_SMTP_PORT` | integer | `1025` | The mail server's port; at least 1. |
| `APP_EMAIL_SMTP_TIMEOUT_SECONDS` | number | `10.0` | The timeout of a call to the mail server; above 0. |
| `APP_EMAIL_FROM_ADDRESS` | text | `noreply@localhost` | The sender address of every email. |
| `APP_EMAIL_PROVIDER` | enum | `smtp` | The adapter that sends the emails: `smtp` (the mail server above, a capture server for development and CI, refused in production) or `resend` (the production provider's HTTP API). `resend` without `APP_EMAIL_RESEND_API_KEY` stops the process at start. |
| `APP_EMAIL_RESEND_API_KEY` | text | `none` | The provider's API key; needed when `APP_EMAIL_PROVIDER` is `resend`, ignored otherwise. Never logged or copied to an error. |
| `APP_EMAIL_RESEND_BASE_URL` | text | `https://api.resend.com` | The address of the provider's API, `http` or `https`; in production `https`. A test points it at a local fake. |
| `APP_EMAIL_RESEND_WEBHOOK_SECRETS` | text | `none` | The signing secrets of the provider's delivery events, each `whsec_` followed by base64, separated by commas so a secret can be rotated with both accepted. Unset, `POST /api/webhooks/resend` answers `404`; a value of another shape stops the process at start. Never logged or copied to an error. |
| `APP_EMAIL_RESEND_TIMEOUT_SECONDS` | number | `10.0` | The timeout of one call to the provider; above 0, at most 60. One send, with its retries, is abandoned after three times this. |
| `APP_ARGON2_MEMORY_KIB` | integer | `19456` | The memory of one Argon2id password hash, in KiB; at least 8 times `APP_ARGON2_PARALLELISM`. A hash already stored keeps the parameters it was made with and is replaced at the next sign-in. |
| `APP_ARGON2_TIME_COST` | integer | `2` | The iterations of one Argon2id password hash; at least 1. |
| `APP_ARGON2_PARALLELISM` | integer | `1` | The lanes of one Argon2id password hash; at least 1. |
| `APP_ARGON2_MEMORY_BUDGET_MIB` | integer | `256` | The memory all the processes of one instance may spend on password hashes at once, in MiB; at least 1. The hashes one process computes at once are this budget, divided by the memory of one hash and by `APP_ARGON2_PROCESSES`, and at least 1. |
| `APP_ARGON2_PROCESSES` | integer | `1` | How many processes of one instance hash passwords and share the budget; at least 1. |
| `APP_SESSION_COOKIE_NAME` | text | `__Host-session` | The name of the session cookie: letters, digits, `-` and `_`. Production starts only with `__Host-session`; development and tests use a plain name such as `session`, since WebKit refuses a `Secure` cookie on `http://localhost` (ADR-0018). |
| `APP_SESSION_COOKIE_SECURE` | boolean | `true` | Whether the session cookie carries `Secure`. Production starts only with `true`; a `__Host-` name needs it. |
| `APP_SESSION_ABSOLUTE_LIFETIME_SECONDS` | integer | `7776000` | How long a cookie session lives from its creation, 90 days; at least `APP_SESSION_IDLE_LIFETIME_SECONDS`, or the process refuses to start: below 14 days, set both. |
| `APP_SESSION_IDLE_LIFETIME_SECONDS` | integer | `1209600` | How long a cookie session lives without a request, 14 days; at least 1. Above `APP_SESSION_ABSOLUTE_LIFETIME_SECONDS`, the process refuses to start. The worker reads it too: its purge deletes the sessions long past it. |
| `APP_BEARER_SESSIONS_ENABLED` | boolean | `false` | Whether a client that is not a browser (the mobile application) can sign in, receive its session's token in the answer and send it in the `Authorization` header. Off, the bearer routes answer `404` with the code `not_found` (they stay in the API document), and the tokens already issued are refused, except by the sign-out, which still ends their session; the others work again if it is turned back on before they expire (ADR-0107). |
| `APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS` | integer | `31536000` | How long a bearer session lives from its sign-in, 365 days; at least `APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS`, or the process refuses to start: below 90 days, set both (ADR-0107). |
| `APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS` | integer | `7776000` | How long a bearer session lives without a request, 90 days; at least 1. Above `APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS`, the process refuses to start, whether or not bearer sessions are on. The worker reads it too, as the cookie's. |
| `APP_REAUTHENTICATION_MAX_AGE_SECONDS` | integer | `600` | How recent the last sign-in or re-authentication of a session must be for a sensitive change, 10 minutes; at least 1 (ADR-0070). |
| `APP_PUBLIC_URL` | text | `none` | The address people use, `http` or `https`, host and port only, no path: the base of the links in emails (`https://app.example.org`). Unset, no sign-up email can be made and a sign-up request is answered `503` with the code `service_unavailable`; a request to delete the account is refused the same way, and the worker needs it too, since it writes the confirmation of a deletion. |
| `APP_BACKOFFICE_URL` | text | `none` | The address of the backoffice, never the public one (ADR-0114): `http` or `https`, host and port only, no path (`https://admin.example.org`). It is the base of the link in an operator's invitation. Unset, no operator can be invited. When it is set, `check_configuration` asks for `https` in production, and for another host name than that of `APP_PUBLIC_URL`. |
| `APP_OPERATOR_TOTP_KEY` | text | `none` | The key that encrypts the operators' authenticator secrets (`stored-formats.md`): 32 bytes in base64 (`openssl rand -base64 32`). Secret, and never kept with the database: whoever holds both can compute the codes. The backoffice process refuses to start in production without it (`CASE-OPS-010`), and `check_configuration` asks for it when `APP_BACKOFFICE_URL` is set; development and tests use a fixed value. There is one key: changing it makes every stored secret unreadable. |
| `APP_OPERATOR_SESSION_IDLE_LIFETIME_SECONDS` | integer | `1800` | How long an operator's session lives without a request, 30 minutes; between 300 and 1800, so it can only be shortened (ADR-0116). |
| `APP_OPERATOR_SESSION_ABSOLUTE_LIFETIME_SECONDS` | integer | `43200` | How long an operator's session lives from the sign-in, 12 hours; between 300 and 43200, so it can only be shortened (ADR-0116). |
| `APP_OPERATOR_FIXED_TOTP_SECRET` | text | `none` | A fixed authenticator secret for the operators of a development or test process: 20 bytes in base32, 32 uppercase characters. An operator who enrolls on such a process receives it in place of a random one, and `operators totp-code` prints its current code. It is known to all, so production refuses to start when it is set (`CASE-OPS-006`), and so does a process that names no environment. Set it for one command, never in `.env`, which every process reads. |
| `APP_APPLICATION_NAME` | text | `Application` | The name of the application in the text of the emails; 1 to 100 characters. |
| `APP_SIGN_UP_LINK_LIFETIME_SECONDS` | integer | `86400` | How long the link of a sign-up email can be used, 24 hours; at least 1. |
| `APP_RESET_LINK_LIFETIME_SECONDS` | integer | `1800` | How long the link of a password reset email can be used, 30 minutes; at least 1. A reset request needs `APP_PUBLIC_URL` too. |
| `APP_EMAIL_CHANGE_LINK_LIFETIME_SECONDS` | integer | `1800` | How long the link of an email change, sent to the new address, can be used, 30 minutes; at least 1. A change request needs `APP_PUBLIC_URL` too. |
| `APP_REAUTHENTICATION_CODE_LIFETIME_SECONDS` | integer | `600` | How long the code emailed to re-authenticate an account with no password can be used, 10 minutes; at least 1 (ADR-0070). Asking for a code needs `APP_PUBLIC_URL` too. |
| `APP_INVITATION_LIFETIME_SECONDS` | integer | `604800` | How long the link of an invitation to an organization can be used, 7 days; at least 1. Inviting needs `APP_PUBLIC_URL` too. |
| `APP_PASSWORD_MINIMUM_LENGTH` | integer | `12` | The fewest characters of a new password; from 8 to 128. A project with higher stakes sets 15 (C02). |
| `APP_TERMS_VERSION` | text | `1` | The version of the terms of use a person accepts at sign-up: letters, digits, `.`, `_` and `-`, 1 to 64 characters (C09). |
| `APP_RATE_LIMIT_SECRET` | text | `none` | The key of the fingerprints the rate-limit counters are kept under (ADR-0085); the same in every copy of the application, and derived from no password; at least 16 characters. Unset in production, the limited routes answer `503` with the code `service_unavailable` and nothing is hashed or sent; development and tests use a fixed value of their own. Never logged. |
| `APP_RATE_LIMIT_TIMEOUT_SECONDS` | number | `2.0` | How long the limiter's statement, and its wait for a lock, may take before the request is refused with `503`; from 0.05 to 30. |
| `APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS` | integer | `900` | The fixed window of the sign-in limits, 15 minutes; from 1 to 86400. |
| `APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX` | integer | `30` | Sign-in attempts one client address (an IPv6 one by its /64) may make in a window; from 1 to 10000; at least the email limit. The address is the one the server resolves: behind a load balancer that is not in `APP_TRUSTED_PROXY_ADDRESSES`, every client has the balancer's address and shares one counter. |
| `APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX` | integer | `10` | Sign-in attempts with one submitted email, from any address, in a window; from 1 to 10000; at least the pair limit. |
| `APP_RATE_LIMIT_SIGN_IN_PAIR_MAX` | integer | `5` | Sign-in attempts of one client address with one submitted email in a window, the strict limit; from 3 to 10000. |
| `APP_RATE_LIMIT_SIGN_UP_WINDOW_SECONDS` | integer | `3600` | The fixed window of the sign-up limits, one hour; from 1 to 86400. |
| `APP_RATE_LIMIT_SIGN_UP_ADDRESS_MAX` | integer | `10` | Sign-up requests one client address may make in a window; from 1 to 10000; at least the email limit. Over it: `429`. |
| `APP_RATE_LIMIT_SIGN_UP_EMAIL_MAX` | integer | `3` | Sign-up requests for one email, from any address, in a window; from 1 to 10000. Over it: the usual `202` and no email. |
| `APP_RATE_LIMIT_RESET_WINDOW_SECONDS` | integer | `3600` | The fixed window of the password reset limits, one hour; from 1 to 86400. |
| `APP_RATE_LIMIT_RESET_ADDRESS_MAX` | integer | `10` | Reset requests one client address may make in a window; from 1 to 10000; at least the email limit. Over it: `429`. |
| `APP_RATE_LIMIT_RESET_EMAIL_MAX` | integer | `3` | Reset requests for one email, from any address, in a window; from 1 to 10000. Over it: the usual `202` and no email. |
| `APP_RATE_LIMIT_REAUTHENTICATION_CODE_WINDOW_SECONDS` | integer | `3600` | The fixed window of the limits on asking for a re-authentication code, one hour; from 1 to 86400. |
| `APP_RATE_LIMIT_REAUTHENTICATION_CODE_ADDRESS_MAX` | integer | `10` | Codes one client address may ask for in a window; from 1 to 10000; at least the account limit. Over it: `429`. |
| `APP_RATE_LIMIT_REAUTHENTICATION_CODE_ACCOUNT_MAX` | integer | `5` | Codes one account may ask for in a window, from all its sessions together; from 1 to 10000. Over it: `429` and no email. |
| `APP_RATE_LIMIT_REAUTHENTICATE_WINDOW_SECONDS` | integer | `900` | The fixed window of the re-authentication limits, 15 minutes; from 1 to 86400. |
| `APP_RATE_LIMIT_REAUTHENTICATE_ADDRESS_MAX` | integer | `30` | Re-authentications, by password or by emailed code, one client address may attempt in a window; from 1 to 10000; at least the account limit. Over it: `429`. |
| `APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX` | integer | `5` | Re-authentications, by password or by emailed code, one account may attempt in a window, from all its sessions together, the right ones counted too; from 3 to 10000. Over it: `429`. |
| `APP_RATE_LIMIT_EMAIL_CHANGE_WINDOW_SECONDS` | integer | `3600` | The fixed window of the email change limits, one hour; from 1 to 86400. |
| `APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX` | integer | `5` | Email change requests one account may make in a window, from all its sessions together; from 1 to 10000; at least the email limit. Over it: `429`. |
| `APP_RATE_LIMIT_EMAIL_CHANGE_EMAIL_MAX` | integer | `3` | Email change requests for one new address, from any account, in a window; from 1 to 10000; at most the account limit. Over it: the usual `202` and no email. |
| `APP_MAX_ORGANIZATIONS_PER_ACCOUNT` | integer | `20` | How many team organizations one account may belong to, the ones it created and the ones it joined; the personal organization does not count; from 1 to 1000. Creating one beyond it: `409` `organization_limit_reached`; accepting an invitation is not refused at it. |
| `APP_RATE_LIMIT_INVITATION_WINDOW_SECONDS` | integer | `3600` | The fixed window of the invitation limit, one hour; from 1 to 86400. |
| `APP_RATE_LIMIT_INVITATION_MAX` | integer | `30` | Invitations one member may send or send again in one organization in a window; from 1 to 10000. Over it: `429`. |
| `APP_RATE_LIMIT_INVITATION_SENDER_MAX` | integer | `60` | Invitations one member may send or send again, in all their organizations together, in a window; from 1 to 10000. Over it: `429`. |
| `APP_RATE_LIMIT_ORGANIZATION_REFUSAL_WINDOW_SECONDS` | integer | `900` | The fixed window of the limit on refused organization addresses, 15 minutes; from 1 to 86400. |
| `APP_RATE_LIMIT_ORGANIZATION_REFUSAL_MAX` | integer | `30` | Requests one account may make in a window to organizations it is not a member of (or that do not exist) before the refusal becomes `429`; from 1 to 10000. Only refusals are counted: the account's requests to its own organizations are never limited. |
| `APP_RATE_LIMIT_OPERATOR_WINDOW_SECONDS` | integer | `900` | The fixed window of the limits on an operator's sign-in and fresh proof, 15 minutes; from 900 to 86400, so it can only be lengthened (ADR-0116). |
| `APP_RATE_LIMIT_OPERATOR_ATTEMPT_MAX` | integer | `5` | Attempts in a window at an operator's password, at the sign-in with one submitted email and at a change of the password together, and, counted apart, attempts of one operator at the second factor of the sign-in and, apart again, at a fresh proof, authenticator and recovery codes together; from 3 to 5, so it can only be lowered (ADR-0116). Right and wrong ones count. Over it: `429`. |
| `APP_RATE_LIMIT_OPERATOR_ADDRESS_MAX` | integer | `30` | Attempts at an operator's password one client address (an IPv6 one by its /64) may make in a window, whatever the emails; from 5 to 10000. Over it: `429`. Behind a proxy that is not in `APP_TRUSTED_PROXY_ADDRESSES`, all operators share one counter. |
| `APP_OIDC_ISSUER` | text | `none` | The address of an external OpenID Connect provider, `http` or `https` with no query (`https://accounts.example.org`); the sign-in through a provider is on only when this, `APP_OIDC_CLIENT_ID` and `APP_OIDC_CLIENT_SECRET` are all set, and needs `APP_PUBLIC_URL`, where the provider returns (`/api/auth/oidc/callback`). Only some of the three set, or no public address, stops the process at start; in production the address must be `https`. Unset, the routes of the provider answer `404` (ADR-0017). |
| `APP_OIDC_CLIENT_ID` | text | `none` | The identifier this application has at the provider; 1 to 255 characters. |
| `APP_OIDC_CLIENT_SECRET` | text | `none` | The secret this application has at the provider. Never logged or copied to an error. |
| `APP_OIDC_TIMEOUT_SECONDS` | number | `5.0` | How long each call to the provider (its discovery document, its keys, its token endpoint) may take; above 0, at most 60. |
| `APP_FRONTEND_DIRECTORY` | path | `none` | The folder of the built frontend. Unset, the backend serves no page. |
| `APP_STORAGE_DIRECTORY` | path | `none` | The folder uploaded files are stored in, on local disk. Unset, the file routes answer `503` with the code `service_unavailable`. |
| `APP_STORAGE_SIGNING_SECRET` | text | `none` | The key that signs the URLs of direct uploads and downloads; at least 16 characters, the same in every copy of the application. Unset in production, the file routes answer `503`; development and tests use a fixed value of their own. Never logged. |
| `APP_STORAGE_S3_BUCKET` | text | `none` | The bucket uploaded files are stored in, on an S3-compatible store, chosen instead of the local disk; 1 to 255 characters. Setting it together with `APP_STORAGE_DIRECTORY`, or without the two keys below, stops the process at start (ADR-0057). |
| `APP_STORAGE_S3_ENDPOINT` | text | `none` | The origin of the store, `http` or `https`, with no credentials, path, query or fragment; unset for Amazon's own. Set for another provider or an emulator; in production it must be `https`. Needs `APP_STORAGE_S3_BUCKET`. |
| `APP_STORAGE_S3_REGION` | text | `us-east-1` | The region of the bucket; 1 to 64 characters. Set without the bucket, it stops the process at start. |
| `APP_STORAGE_S3_ACCESS_KEY_ID` | text | `none` | The identifier of the access key; required with the bucket. |
| `APP_STORAGE_S3_SECRET_ACCESS_KEY` | text | `none` | The secret of the access key; required with the bucket, not empty. Never logged. |
| `APP_STORAGE_MAX_BYTES_PER_ORGANIZATION` | integer | `1073741824` | What the files of one organization may weigh together, in bytes; above 0. A `ready` file counts for its size and an upload in progress for the size it announced; a data export and a file being deleted do not count. An upload that would pass it is refused with `409` and the code `storage_quota_reached`, when it is announced and again when it would become `ready`. Lowering it deletes nothing. |
| `APP_STORAGE_MAX_PENDING_UPLOADS_PER_ORGANIZATION` | integer | `50` | How many uploads one organization may have announced and not finished; from 1 to 10000. Announcing one more: `409` `conflict`, until one of them finishes, is refused or is cleaned up after 24 hours. |
| `APP_ITEM_ATTACHMENTS_MAX` | integer | `20` | How many files one item may carry; from 1 to 50, the size of a default page of the list. Attaching one more is refused with `409` and the code `attachment_limit_reached`. |
| `APP_EXPORT_MAX_SIZE_BYTES` | integer | `1073741824` | The most the archive of an account's data export may weigh, in bytes; above 0. An export that would weigh more fails, and the person is told it could not be made. |
| `APP_LOG_LEVEL` | enum | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. |
| `OTEL_SERVICE_NAME` | text | `app` | The service name on traces and metrics. |
| `OTEL_TRACES_SAMPLER` | enum | `parentbased_always_on` | Which traces are recorded: `always_on`, `always_off`, `traceidratio`, `parentbased_always_on`, `parentbased_always_off` or `parentbased_traceidratio`. The name ignores case and an empty value is unset. The default records every trace, unless the caller's `traceparent` header says not to; `parentbased_*` samplers follow that header (a caller can then force a trace), `traceidratio` and `always_*` ignore it. |
| `OTEL_TRACES_SAMPLER_ARG` | number | `1.0` | The ratio of the two ratio samplers, from 0 to 1 (`0.1` records one trace in ten); ignored by the others. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | text | `none` | Where telemetry is exported. With no endpoint, no exporter exists and nothing leaves the process. |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | text | `none` | The same, for traces only. |
| `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` | text | `none` | The same, for metrics only. |

Two families are read without being rows above. `FLAG_<NAME>` sets the release flag `<NAME>` (upper case) to `true`, `false`, `1` or `0`; anything else stops the process at start, naming the variable. A flag with no variable is off unless its declaration says otherwise, and every flag is on in the `test` environment. The OpenTelemetry SDK reads its own `OTEL_*` variables (exporters, headers) as the OpenTelemetry specification defines them; this file lists only those a backend reads itself.

## Log lines

A backend writes one JSON object per line, on standard error. These keys are on every line, in every backend:

| Key | Type | Meaning |
| --- | --- | --- |
| `timestamp` | text | The instant, RFC 3339 in UTC with six fractional digits (`2026-12-15T09:20:00.123456Z`). |
| `level` | text | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. |
| `message` | text | The event, with secrets redacted. |
| `request_id` | text or `null` | The identifier of the request being handled; `null` outside a request. |
| `trace_id` | text or `null` | The trace of the open span, 32 lower-case hexadecimal digits; `null` with no open span. |
| `span_id` | text or `null` | The open span, 16 lower-case hexadecimal digits; `null` with no open span. |

The three identifier keys are always present, with `null` when there is nothing to put in them. A line may carry other keys (the logger's name, fields passed with the event, an `exception` with its type and frames and never its message); a reader relies only on the six above.
