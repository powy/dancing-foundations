# Behavior cases

The rules a document cannot express (ADR-0124 rule 5, spec [CTR](../docs/specs/CTR-backend-neutral-contract.md), CTR-R11). Each has an identifier that is never renumbered, never reused, and never moved to another area:

- A `CONF-<AREA>-NNN` identifier: the conformance suite proves it, black-box, against every backend. The suite's test title starts with the identifier.
- A `CASE-<AREA>-NNN` identifier: HTTP cannot see it, so each backend proves it with a test of its own that carries the identifier (in the FastAPI backend, `@pytest.mark.req("CASE-…")`). A `CASE-` line also says why it cannot be black-box.

The areas are the closed list of ADR-0124 (rule 5): `AUTH`, `SESSION`, `ORG`, `ITEMS`, `FILES`, `ERR`, `LIST`, `CONC`, `STATIC`, `EMAIL`, `MOBILE`, `OPS`, `PRIV`, `CONFIG`, `PROC`, `JOBS`, `TXN`, `DB`, `HOOKS`. `mise run lint` refuses an identifier with another area, a repeated one, and a line of the lists below that has none.

A line is `` - `<identifier>`: <the guarantee, in one sentence>. Source: <the record or the proof>. `` and, for a `CASE-`, ` Not black-box: <why>.` The guarantee is about behavior; a value that is private to a backend (the content of a cursor, an `ETag`, the fingerprint of an idempotent request, the rate-limit key) is never part of one.

This file grows with every slice that builds something observable. What it covers so far is the error format and validation, configuration, health, serving and the security headers, values private to a backend, background work and transactions; the other parts of CTR-R11 arrive with the slice that builds them.

## Background work

- `CASE-JOBS-001`: A job enqueued inside a transaction that rolls back is not written: no job exists afterwards, and the business rows of that transaction are gone with it. Source: ADR-0053, ADR-0052. Not black-box: the suite never reads the database (CTR-D15) and the job queue has no public route.
- `CASE-JOBS-002`: A job enqueued inside a transaction that commits is written exactly once, together with the business rows, and no other connection sees either before the commit. Source: ADR-0053. Not black-box: the same reason as `CASE-JOBS-001`.
- `CASE-JOBS-003`: A job whose worker was killed while running it is run again by another worker and finishes, within a bounded number of attempts. Source: ADR-0052, ADR-0080. Not black-box: it needs a worker killed in the middle of a job, and the worker is not an address the suite receives.
- `CASE-JOBS-004`: Every status of the job engine maps to one of `pending`, `running`, `succeeded`, `failed`, `canceled`, and `stalled` is a boolean that is true only on a running job. Source: ADR-0123 point 3, CTR-R22. Not black-box: no route or command shows a job yet; the rule is a function of the backend, proved where the engine's own words are known.

## Transactions

- `CASE-TXN-001`: When the database refuses a commit after the route wrote, the client gets an error response (a problem document with status `500` and the code `internal_error`), never a success; nothing the transaction wrote remains; and no text of the database's message or of the submitted values is in the response. Source: ADR-0083, ADR-0091 rule 3. Not black-box: it needs a constraint checked at the commit that no public route can trigger.
- `CASE-TXN-003`: When the database refuses the commit of a sign-up's completion, the client gets the error response of `CASE-TXN-001`, no session cookie is set, and the account, its credential, its session, the acceptance of the terms, the log line and the consumption of the link are all gone. Source: ADR-0083, ADR-0072. Not black-box: it needs a constraint checked at the commit that no public route can trigger.
- `CASE-TXN-002`: No database transaction is open while a job or a request waits on a call to an external service. Source: ADR-0009, ADR-0065. Not black-box: it is seen from the database's own list of sessions, which the suite never opens.

## Errors and validation

The codes themselves are in `problem-codes.json` (CTR-R8). These lines are the rules about how they are used. `conformance/errors/` holds the table of invalid inputs with their expected codes, one fault at a time for a shape error. Its rows for a body (`CONF-ERR-003` to `CONF-ERR-008`) arrive with the first route that reads one; until then the FastAPI backend's own tests prove those lines.

- `CONF-ERR-001`: Every error response is `application/problem+json` with exactly the members `type`, `title`, `status`, `code`, `params`, `errors` and `request_id`, and its `status` is the HTTP status. Source: ADR-0083.
- `CONF-ERR-002`: The `code` of an error response, and of every entry of `errors`, is listed in `problem-codes.json`; `type` is `/problems/` followed by the code with its underscores written as dashes; `params` has exactly the parameters the schema of that code lists. Source: ADR-0083, CTR-R8.
- `CONF-ERR-003`: The `location` of an entry of `errors` is the source of the value (`body`, `query`, `path`, `header` or `cookie`), then the path of the field, a name for an object and a number for a position in a list (`["body", "title"]`, `["body", "items", 2, "name"]`). A segment that is not shaped like a field name is written `*`. Source: ADR-0083, CTR-R10.
- `CONF-ERR-004`: `errors` is unordered: a client compares it as a set of (`location`, `code`, `params`). Source: CTR-R10.
- `CONF-ERR-005`: A body with a shape error (a value of the wrong JSON type, a missing required field, a field the route does not know) is answered `422` with the code `validation_failed` and at least one entry of `errors`, whose code is `invalid_type`, `required` or `unknown_field`. Source: CTR-R10.
- `CONF-ERR-006`: A body that is not JSON is answered `400` with the code `malformed_json` and one entry of `errors`, located at `["body"]`, with the code `invalid_json`. The position of the fault is not in the answer. Source: CTR-R9, CTR-R10.
- `CONF-ERR-007`: A body of the right shape that breaks constraints lists every one it breaks, one entry each, with the code of the constraint (`string_too_short`, `string_too_long`, `too_short`, `too_long`, `greater_than`, `greater_than_or_equal`, `less_than`, `less_than_or_equal`, `invalid_format`, `invalid_choice`) and its limit as the parameter (`max_length`, `min_length`, `gt`, `ge`, `lt`, `le`). Source: CTR-R9, CTR-R10.
- `CONF-ERR-008`: A route that reads a JSON body refuses a body whose `Content-Type` names another media type with `415` and the code `unsupported_media_type`, before it reads the body. A request with no `Content-Type` is read as JSON. Source: CTR-R9.
- `CONF-ERR-009`: A query parameter the route does not declare is answered `422` with the code `validation_failed` and, for each such parameter, an entry located at `["query", <name>]` with the code `unknown_parameter`; the route does not run. Source: CTR-R9.
- `CONF-ERR-010`: No submitted value, no message of the language or of a library, and no constraint other than the ones a code lists as parameters is in an error response. Source: ADR-0083.
- `CONF-ERR-011`: A route that does not exist is, for a request that passes the checks of `CONF-SESSION-001` and `CONF-SESSION-002` (a safe method, or an unsafe one with its proof), answered `404` with the code `not_found`, and a method that a health check or a page address does not allow `405` with the code `method_not_allowed` and the `Allow` header. Source: ADR-0083.
- `CONF-ERR-012`: A failure of the server is answered `500` with the code `internal_error` and the `request_id`, and nothing else of the failure. Source: ADR-0083, ADR-0091.

## Configuration and health

- `CONF-CONFIG-001`: `GET /api/config` answers without any credential, with the members of its schema only: `flags` (the release flags marked for the frontend, each a boolean) and `enabled_languages` (the languages of `ENABLED_LOCALES`, in the configured order), and with `Cache-Control: no-cache`. Source: ADR-0082, ADR-0089, CTR-R27.
- `CONF-CONFIG-002`: `GET /api/config` carries nothing of the settings but those two lists: no secret, address or setting name is in the body. Source: ADR-0082.
- `CONF-PROC-001`: `GET /healthz` answers `200` with `{"status": "ok"}`. Source: ADR-0080.
- `CONF-PROC-002`: `GET /readyz` answers `200` with `{"status": "ready"}` while the database answers and the process is not stopping. Source: ADR-0080.

## Serving and security headers

- `CONF-STATIC-001`: Every response, whatever its status and its kind (a page, a file, an API answer, an error), carries `Strict-Transport-Security: max-age=63072000; includeSubDomains`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and the `Content-Security-Policy` of ADR-0099 with its exact value. Source: ADR-0099, CTR-R27.
- `CONF-STATIC-002`: An address no route took, with no extension and outside `/api`, answers `200` with the HTML page and `Cache-Control: no-cache`. Source: ADR-0082.
- `CONF-STATIC-003`: A built file whose name carries a fingerprint of its content is sent with `Cache-Control: public, max-age=31536000, immutable`. Source: ADR-0082.
- `CONF-STATIC-004`: A file that does not exist (under `assets/`, or an address with an extension) is a real `404` with `Cache-Control: no-store`, never the HTML page. Source: ADR-0082.
- `CONF-STATIC-005`: An unknown address under `/api` is a `404` problem document with the code `not_found`, never the HTML page. Source: ADR-0082, ADR-0083.
- `CONF-STATIC-006`: A method other than `GET` or `HEAD` on a page address, and any method the health checks do not take, is a `405` problem document with the code `method_not_allowed` and an `Allow` header. Source: ADR-0082.

## Sessions and CSRF

The checks that run before routing, on every address under `/api`. The cases that need a signed-in session (the cookie a sign-in sets, expiry with short lifetimes, rotation, revocation) arrive with the `CONF-AUTH-` cases of the account pages, since a session needs an account and an account needs a link in an email.

- `CONF-SESSION-001`: A request under `/api` with a method other than `GET`, `HEAD` or `OPTIONS` that has no `Origin` header, or whose `Origin` is not the address it was made to (its scheme, host and port), is answered `403` with the code `csrf_failed`, before any route runs, even for an address no route serves. Source: ADR-0018, CSRF contract.
- `CONF-SESSION-002`: The same request with the right `Origin` but without the header `X-CSRF-Protection: 1` is answered `403` with the code `csrf_failed`. Source: ADR-0018, CSRF contract.
- `CONF-SESSION-003`: A request with the right `Origin` and the header reaches routing: for a route that does not answer the method, the answer of routing (`404` with the code `not_found`, or `405`), not `403`. Source: ADR-0018, CSRF contract.
- `CONF-SESSION-004`: `GET`, `HEAD` and `OPTIONS` need neither the `Origin` nor the header: such a request is never answered `403` by this check. Source: ADR-0018, CSRF contract.
- `CONF-SESSION-005`: A request that carries the session cookie and an `Authorization` header, whatever their values and the method, is answered `400` with the code `bad_request`; a bogus `Authorization` header with no cookie does not skip the CSRF check. Source: ADR-0018, session contract.
- `CASE-SESSION-001`: A session or single-use token is 32 bytes from the secure random generator, written as 43 characters of base64url without padding, and stored as the SHA-256 of the 32 bytes; a value that is not the canonical form of a token is no token, and a token is never in the text of an error or a representation. Source: `stored-formats.md`, ADR-0018, CTR-R15. Not black-box: the stored hash is in the database, which the suite never reads (CTR-D15).
- `CASE-SESSION-002`: A session is refused once its absolute expiry has come or once its idle lifetime has passed since it was last seen, with one and the same outcome for both; `last_seen_at` is due for an update only when five minutes have passed since the last one. Source: ADR-0018. Not black-box: the instant of the last update is a database column, and no route reads a session yet.
- `CASE-SESSION-003`: The session cookie of production is `__Host-session` with `Secure`, `HttpOnly`, `Path=/`, `SameSite=Lax` and no `Domain`; development and tests use a plain name without `Secure` and the same other attributes; clearing it sets the same name and attributes with `Max-Age=0`; production refuses to start with another name or without `Secure`. Source: ADR-0018, ADR-0082. Not black-box: a refused start is no response, and a sign-in sets the cookie only for an account. The cookie test of ADR-0082 proves it in the three browsers once the pages exist; it is written and skipped until then.
- `CASE-SESSION-004`: Two cookies of the session's name in one request are no session: neither is read. Source: ADR-0018. Not black-box: no route reads a session yet.
- `CASE-SESSION-005`: The credentials of a request are one of three: a cookie (or none), a cookie together with a bearer header (refused), or a bearer header alone (not accepted, since no bearer token is issued). Source: ADR-0018. Not black-box: the decision is seen through `CONF-SESSION-005`, and the bearer-only case needs the bearer routes.
- `CASE-SESSION-006`: The CSRF decision is a function of the method, the `Origin` and `X-CSRF-Protection` headers and the address the request was made to: `Origin` that is `null`, another scheme, another host or another port is refused. Source: ADR-0018. Not black-box: the table of refused values is the unit proof behind `CONF-SESSION-001` and `CONF-SESSION-002`.

## Sign-up

The two routes of C02's sign-up: a request for a link by email, and the completion with a password and the terms. What is written in the database is the `CASE-` lines; what a client can see is the `CONF-` lines. A completion with a valid link answers `201` with the `account_id` and the normalized `email` and sets the session cookie of ADR-0018; a valid link is in an email and the conformance stack has no mail server yet, so that answer is proved by `CASE-AUTH-002` until a case reads the mail.

- `CONF-AUTH-001`: A sign-up request for a well-formed address is answered `202` with no body and `Cache-Control: no-store`, whatever the address; an address that is not one (no `@`, two `@`, nothing before it) is answered `422` with the code `validation_failed` and an entry at `["body", "email"]` with the code `invalid_format`, and a `language` the application does not offer an entry at `["body", "language"]` with the code `invalid_choice`. Source: C02 (sign-up, points 1 and 2), ADR-0070 point 4.
- `CONF-AUTH-002`: A completion with a link that is unknown, not a token, already used or expired is answered `400` with the code `invalid_link`, and the answers for these four are alike: nothing tells which it was. Source: C02 (sign-up, point 3), ADR-0070.
- `CONF-AUTH-003`: A completion whose password is shorter than the minimum is answered `422` with an entry at `["body", "password"]` with the code `string_too_short` and the parameter `min_length`; one in the list of common passwords, in any letter case, with the code `password_too_common`; one longer than 1024 characters with `string_too_long`; a `terms_version` other than the version in force with an entry at `["body", "terms_version"]` and the code `invalid_choice`. Every fault is listed, and the check comes before the one on the link, so the answer does not tell whether a link is valid. Source: C02 (sign-up, point 4), C09.
- `CASE-AUTH-001`: A sign-up request for an address with no account stores one pending link for the normalized address (a token valid 24 hours by default, stored as its hash, with the language) and queues one email that carries it; for an address with an account it stores no link and queues the email that says so; the two requests get the same answer, and a request refused for its address or its language writes nothing. Source: C02, ADR-0070, `stored-formats.md`. Not black-box: the link and the email are in the database, which the suite never reads (CTR-D15), and the mail server is not an address the suite receives.
- `CASE-AUTH-002`: A completion writes, in one transaction, the account (active, the verified address), its local sign-in method (the issuer `local`, the account's identifier as subject), its credential (an Argon2id hash of the password), the acceptance of the terms (the version, the date), its first cookie session (only the hash of the token) and the log line `auth.sign_up_completed` with no details, and consumes the link with one statement; a link that is used, expired or unknown writes nothing; a refused password or terms version leaves the link usable. Source: C02, C09, `stored-formats.md`. Not black-box: it reads the tables.
- `CASE-AUTH-009`: A completion also writes, in the same transaction as `CASE-AUTH-002`, the account's profile (one row, no display name), its personal organization (`is_personal`, no name, the account as its personal account) and the account's membership of it as `owner`; each account has exactly one personal organization, and a failure at any of these writes, or at the commit, leaves no account, no organization, no membership and no profile. Source: ADR-0044, ADR-0054, ADR-0072, `stored-formats.md`. Not black-box: it reads the tables.
- `CASE-AUTH-005`: A completion whose address has an account by the time it is made, because another link for it was completed first, is answered `409` with the code `conflict`, before the password is hashed, and the link stays unused. Source: C02, ADR-0069. Not black-box: it needs two links, and a link is in an email the suite cannot read.
- `CASE-AUTH-003`: An email address is normalized as `stored-formats.md` writes it (trimmed of Unicode white space, NFC, full lowercase mapping, NFC again, exactly one `@` with something on each side, at most 254 bytes), and an address it refuses is no address. Source: `stored-formats.md`. Not black-box: the function is a unit; its effect is seen through `CASE-AUTH-001`.
- `CASE-AUTH-004`: A password is acceptable when it has at least the configured number of characters (code points, never changed or trimmed), at most 1024, and is not in the shipped list of common passwords (compared in lower case); the checks need no network. Source: C02 (sign-up, point 4). Not black-box: the list is private to the package; its effect is seen through `CONF-AUTH-003`.
- `CONF-AUTH-004`: A sign-in whose address has no account, whose address is not one, or whose password is wrong is answered `401` with the code `unauthenticated` and `Cache-Control: no-store`, sets no cookie, and the answers for these are alike: nothing tells which it was. A body with a missing or unknown field, or a password longer than 1024 characters, is answered `422` with `validation_failed` before any password is checked. Source: C02 (sign in, point 1), ADR-0019.
- `CONF-AUTH-005`: A sign-out answers `204` with no body and `Cache-Control: no-store`, and clears the session cookie (the same name and attributes, `Max-Age=0`), whether or not the request carried a session: ending a session that does not exist is not an error. Source: C02 (sign out, point 3), ADR-0018.
- `CONF-AUTH-006`: A sign-in and a sign-out without the `Origin` and `X-CSRF-Protection` proof are answered `403` with the code `csrf_failed`, as every request that changes state. Source: ADR-0018, CSRF contract.
- `CASE-AUTH-006`: A sign-in with the right password for an active account answers `200` with the `account_id` and the normalized `email`, sets the session cookie of ADR-0018, stores one session (only the hash of its token), writes the log line `auth.sign_in_succeeded` with the method `local`, and ends the session the request carried, so a token never outlives a sign-in; a hash made with parameters other than the settings is replaced in the same sign-in. A wrong password, an unknown address and an account that is not `active` store no session and write the one log line `auth.sign_in_failed` with the method `local`, and no actor for an unknown address. Source: C02 (sign in, points 1 and 2), ADR-0018, ADR-0019, `stored-formats.md`. Not black-box: it reads the tables, and the suite has no account whose password it knows until a case reads the mail.
- `CASE-AUTH-007`: Every refused sign-in verifies the submitted password against one hash: the stored one, or the dummy hash of the process for an address no account has, an address that is not one and an account that is not `active`. Source: ADR-0019, `stored-formats.md`. Not black-box: it is the work done, not a response.
- `CASE-AUTH-008`: A sign-out deletes the session of the request, and only it, from the database, and writes the log line `auth.sign_out` with no details; a request with no session, with a token that is not one, or whose session is already ended writes nothing and is not an error. Source: C02 (sign out, point 3), ADR-0018. Not black-box: the suite never reads the sessions table, and it has no session until a case reads the mail.
- `CASE-EMAIL-001`: An email queued by a request that fails is never sent, and one queued by a request that commits arrives at the mail server once, with its link. Source: ADR-0020, ADR-0041, ADR-0072. Not black-box: it needs the mail server and a failing commit.

## Values private to a backend

These values exist, but their content is not part of the contract: a client never reads, builds or compares them for anything but equality, and two backends may write them differently. Only the behavior around them is contract, in the lines of the other sections.

- The content of a cursor: a client sends back the one it received, and a cursor it did not receive is refused.
- An `ETag`: a client sends back the one it received in `If-Match`; its form is not read.
- The fingerprint of an idempotent request: what a backend compares to tell a repeated request from a different one under the same `Idempotency-Key`.
- The rate-limit key: what a backend counts a request against.

## Jobs shown outside the engine

Wherever a job is shown outside the engine (a command's output, later a route), it has at least these fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | text | Opaque: a reader never parses it or compares it by order. |
| `status` | text | One of `pending`, `running`, `succeeded`, `failed`, `canceled`. |
| `stalled` | boolean | True only on a `running` job whose worker has stopped; always false on any other status. |
| `created_at` | text | RFC 3339 in UTC with six fractional digits. |

A surface may add fields of its own (the operator API does). The mapping from the engine's words to these statuses is one function in each backend, with a test (`CASE-JOBS-004`). `stalled` is not a status.
