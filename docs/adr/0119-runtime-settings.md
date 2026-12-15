# ADR-0119: Runtime settings: a small typed table for operational switches, edited by operators

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Operations
- **Priority:** P2 (a real choice, a clear recommendation; the table can be replaced by a flag service later behind the same service)
- **Related:** spec decisions BKO-D7, MOB-D12 (ads switch), MOB-D40 (maintenance screen and announcement on mobile); the mobile spec (`MOB`) is proposed separately and is not in the repository yet. When accepted, it changes ADR-0089, which says the foundation defines no operational switch; its status line then says so

**What is decided.** Some values must change while the product runs, without a deployment, by a person who is not a developer: maintenance mode, an announcement shown to everyone, later whether ads are shown (ADR-0112, ads, proposed separately). Today every setting comes from environment variables read at start (ADR-0040), and release flags live in the typed configuration on purpose (ADR-0089). This decides where the operational switches live, and what the backoffice shows of the rest of the configuration.

| Option | Pros | Cons |
| --- | --- | --- |
| **A `runtime_settings` table: one row per declared setting, typed and validated, changed through an operation with an audit record, read through a short cache (chosen)** | A switch takes effect in seconds, on every process; who changed what, when and why is recorded; no new service; the list of settings is code, so a setting cannot be invented from the backoffice; one table and one contract that every backend implements the same way | A table, a cache and a default for each setting; a value in the database can differ between environments without a file showing it |
| Environment variables, as today | One mechanism; the value is in the deployment's configuration | A change is a restart or a redeployment, by someone with access to the host: too slow for maintenance mode, and out of reach of support |
| A feature-flag service or SDK (OpenFeature with a provider; Unleash, Flagsmith, GrowthBook self-hosted or hosted) | Targeting, percentages, history, a ready interface; OpenFeature is a vendor-neutral standard with SDKs in the three backend languages | A service to run or an external account, for a handful of global switches; a second place for permissions and audit. Stays the path for a project that needs targeting or experiments |

**Justification.** These values are few, global and operational. They need the audit and the permissions the backoffice already has, not a product. ADR-0089 refused flags in the database for a different thing: unfinished code hidden for weeks. Both records hold together, with a line between them (rule 5).

**Rules.**

1. **Declared in code.** A registry lists each setting: key, type (a schema), default, description, whether it is public, and the capability needed to change it (ADR-0117). An unknown key cannot be written. A value is validated on write, including the rules between its fields.
2. **The default applies when no row exists**, so a new clone and the tests need no seed. The default may come from an environment variable; once a row exists, the row wins.
3. **One service to write**, reached by the operator API (`POST /api/operator/runtime-settings/{key}/set`, ADR-0190) and by the command line. Every backend has the command that sets `maintenance` (required set of `contract/commands.md`); commands for the other settings are the FastAPI catalog's only. It checks the capability, requires `If-Match` with the row's version (ADR-0067) and a reason, and writes the row and the audit record in one transaction, with the previous and the new value.
4. **Read through a short cache**, per process: a value is read again from the database when it is older than a few seconds (default 5), by the request that needs it. A switch is therefore never instantaneous, and the screen that changes one says so. What is contract is the bound (a change is seen within the configured delay); how a backend caches is its own.
5. **Not for release flags, secrets or anything needed before the database answers.** Unfinished code stays behind the flags of ADR-0089. A secret stays in the environment. A setting needed to start, or to connect, cannot live in the database.
6. **A failure never changes a value silently.** When the database does not answer, a process keeps the last value it read. When a stored value no longer validates (after a release went back), the process keeps the last valid value it read, or the default if it has none, and reports an error; the health report lists such rows, and rows whose key is no longer declared.
7. **A stored value is a data format.** Its shape changes as the schema does (ADR-0075): add a field with a default first, remove one release later. With several backends, the shape of each foundation setting is part of the shared contract: the JSON schema of the value is in the operator API's OpenAPI document (`contract/openapi-operator.json`), the stored JSONB shape is in `contract/stored-formats.md`, and the table itself is in `contract/schema.sql`, created by each backend's own migration tool (ADR-0121).
8. **What clients may see goes through `GET /api/config`**, by the explicit list of ADR-0082; a runtime setting is never public unless its declaration says so.
9. **Retention.** The table is declared in the retention registry as kept for the life of the product; its history is the audit log (ADR-0079).

**The settings of the foundation.**

| Key | Value | Built |
| --- | --- | --- |
| `maintenance` | off, or on with a message key and an expected end | Yes |
| `announcement` | off, or on with a level (`info`, `warning`), a text per enabled language (plain text, 280 characters at most, no markup), an optional link to an allow-listed address, a start and an end | Yes |
| `signups` | open, or paused with a message key | Designed; built by a project under abuse |
| `ads` | ADR-0112 | Designed, with ads |

**What the backoffice shows but does not change.** The same screen has a second, read-only part, "Deployment configuration", so an operator sees in one place what is on: the release flags of ADR-0089 and their state, the enabled languages, the active sign-in providers, the minimum and latest application versions of ADR-0111 (versions of the installed mobile application, proposed separately), the upload limit. These values stay typed configuration and change by a reviewed change. The minimum supported application version is deliberately not a runtime setting (ADR-0111, rule 3): raising it locks people out, and it must change together with files of the repository.

**Maintenance mode, precisely.** It is a switch on the public application's traffic, nothing more. When on, the public API answers `503` with the problem code `maintenance` and a `Retry-After` header; the web and mobile applications show a waiting screen, which both decide from the `maintenance` field of `GET /api/config` (the state, the message key and the expected end). The mobile application needs nothing else from the backoffice, and has no slice of its own for it: the waiting screen and the banner are delivered on web and mobile by BKO-S9. Still served: the health addresses, `GET /api/config`, and the reception of webhooks, which are stored and processed as usual (ADR-0066). The backoffice is not affected: it is how the mode is turned off. The worker, the scheduled tasks and the command line keep running: this mode does not make a migration safe, and the announced maintenance of ADR-0075 remains a procedure of its own, which may use this switch for its public face.

**The two fields of `GET /api/config`, precisely.** Each is `null` when off. When on, `maintenance` is `{ "message_key": text, "expected_end_at": instant or null }` and `announcement` is `{ "level": "info" or "warning", "text": text in the request's language, "link": address or null, "ends_at": instant or null }`. Both fields are always present in the response, so an installed application never meets a missing field (ADR-0111).

**The announcement, precisely.** `GET /api/config` carries the active announcement in its `announcement` field (level, text in the enabled languages, link, end). The web application shows it as a dismissible banner; the mobile application does the same when a project has it, reading the same `GET /api/config`. The text is plain text typed by an operator: it is rendered as text, never as markup, and the link must match an allow-list in configuration, so the backoffice cannot be used to put a phishing link in front of every account.

**Discussion.**

- **Why not OpenFeature now.** It is the right abstraction when a project has percentage rollouts or per-organization targeting. The service of rule 3 is a single place to swap for it later; nothing in the callers changes.
- **Three backends.** The table, the value shapes, the delay within which a change is seen and the maintenance behavior are contract, tested by the conformance suite (ADR-0124): the same row must mean the same thing whichever backend reads it. The cache behind that delay is each backend's own code.

**Depends on:** ADR-0040, ADR-0047, ADR-0066, ADR-0067, ADR-0075, ADR-0077, ADR-0079, ADR-0080, ADR-0082, ADR-0083, ADR-0089, ADR-0111, ADR-0112, ADR-0117, ADR-0121, ADR-0124, ADR-0190.

## Sources

- [OpenFeature](https://openfeature.dev/) (vendor-neutral flag API; version and SDK status not re-checked on 2026-12-14)
- [The Twelve-Factor App, config](https://12factor.net/config)
