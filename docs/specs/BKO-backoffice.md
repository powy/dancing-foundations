# BKO: Backoffice

Scope: backoffice
Status: draft

**How to read this spec.** Nothing here is approved. IDs are never renumbered or reused: a removed requirement or question is struck, and new ones continue the numbering. Each important technical choice has a decision record, status *Proposed* (ADR-0113 to ADR-0119, ADR-0190 and ADR-0191), with its alternatives, reasons and sources checked on 2026-12-14. Smaller choices are in *Decisions*, each with a priority: **P1** hard to change later, **P2** a real choice with a clear recommendation, **P3** almost decided. The owner's answers go in *Open questions*; the default applies where a line is left empty.

**Documents this spec refers to.** Subjects shared by every backend are decided in the shared records, not here: the API contract and how documents are compared (ADR-0120), schema and migrations (ADR-0121), authentication of accounts (ADR-0122), layout, process interface and CI (ADR-0123), the conformance suite (ADR-0124), what "compatible" means and the dated gaps (ADR-0125). The specs of the mobile application (`MOB`), of the Nest.js backend (`NEST`) and of the Rust backend (`RUST`) are proposed separately and are not in the repository yet; their slice IDs (MOB-S4, NEST-S9, RUST-S9) are cited as they stand. The same holds for two records: ADR-0107 (mobile sessions and their bearer transport) and ADR-0111 (minimum application versions).

Words used: an *operator* is a person who runs the product (support, administrators), never a customer. An *account* is a customer's registration (ADR-0090). A *module* is one area of the backoffice (accounts, jobs...). A *resource* is a kind of record an operator can list and open. An *operation* is a named change (block an account). A *capability* is an operator's permission to read a module or run an operation.

## Goal

The people who run a product built on the foundation have a web application, the backoffice, to manage it while it runs: find and understand any account or organization, answer support requests, see the product's health, repair what failed (jobs, emails, webhooks, files), switch operational settings, and manage who is an operator. It is:

- **Complete.** Every entity of the foundation can be searched, listed, filtered, opened and exported. Every repair an operator needs has a named operation.
- **Practical.** Global search, a command palette, links that keep their filters, bulk actions with safeguards, CSV export, a dashboard that shows what needs attention.
- **Evolutive.** A derived project adds an entity or an operation by following one short recipe, and the backoffice shows only what the connected backend has.
- **Safe.** Every action goes through the application's own rules, is allowed by a named capability, asks for a reason and leaves a trace. Reads of personal data are recorded.
- **Independent of the backend.** It talks to the backend through the HTTP API only, so the same build works with the FastAPI, Nest.js or Rust backend.

## Non-goals

- A generic editor of database tables, generic create/update/delete for operators, a query console (ADR-0113).
- Acting as an account; the read-only "view as" is designed only (ADR-0118).
- Changing an account's personal data on its behalf (email, name); merging two accounts (ADR-0070 never merges by email).
- Business reporting and charts. The dashboard shows health and queues, not revenue or growth.
- Approval of an operation by a second operator: designed, built by the project (ADR-0117).
- Editing the legal pages or the translations: they are files of the repository, changed by a reviewed change (C09, ADR-0076).
- Billing, push notifications, moderation, support notes: their place is designed (module list below), their screens are a project's.
- Replacing the operations command line of ADR-0074: both stay.
- Company single sign-on for operators: designed only (ADR-0116).
- A desktop application; a mobile layout. The backoffice is used in a desktop browser, 1280 pixels wide or more.

## Functional scope, by module

"Built" means built in the scaffold by the slice named. "Designed" means this spec gives its place and its contract, and a project builds it. Priority is the order of value: 1 first.

| Module | What an operator does there | Status | Priority | Slice |
| --- | --- | --- | --- | --- |
| Sign-in and own profile | Accept an invitation, sign in with a second factor, change password, manage factors and recovery codes, see and end own sessions | Built | 1 | S1, S2, S3 |
| Operators | List, invite, change role, suspend, reactivate, reset access; read the permission matrix; see who has not signed in for 90 days | Built | 1 | S3 |
| Accounts | Search by email or identifier; open: status, sign-in methods, sessions, organizations and roles, pending sign-up or email change, sign-in events, emails sent, activity, terms accepted, deletion and export requests. Operations: revoke sessions, block, unblock, send again a pending email, send a password reset, clear a sign-in limit, start or cancel deletion, start a data export delivered to the account | Built | 1 | S4 |
| Organizations | List and search; open: members and roles, pending invitations, items, files and storage used, activity. Operations: appoint an owner where none exists, start deletion (with preview) | Built | 1 | S5 |
| Items (the example entity) | List across organizations, filter by organization and creator, open, remove with a reason. It is the module a project copies for its own entities | Built | 1 | S5 |
| Dashboard | What needs attention: failed and stalled jobs, emails in failure, failed webhooks, accounts whose deletion is stuck, organizations without owner, invalid runtime settings; recent operator activity; maintenance and announcement state | Built | 2 | S6 |
| Health | The diagnostics report: database, migrations and schema state, queue, outbox, webhooks, stored files, rate limiter; versions deployed (backend, contract, backoffice build); partial when a part does not answer | Built | 2 | S6 |
| Jobs | List by status, open a job with its error (as a trace identifier, never a payload), retry, cancel; scheduled tasks with their last run | Built | 2 | S6 |
| Emails | Outbox list by state and template, delivery events, send a failed email again; addresses marked undeliverable | Built | 2 | S7 |
| Webhooks | Received events by provider and state, replay an event's processing | Built | 2 | S7 |
| Files and storage | File records by organization and state (metadata only), run the reconciliation, delete orphan objects after a preview | Built | 3 | S7 |
| Audit log explorer | Every event by operator, account, organization, action, target and date; sign-in events; access events (for `lead`) | Built | 2 | S8 |
| Search, export, bulk | Global search and command palette; paste any identifier to open its record; CSV export of lists; bulk operations on up to 100 selected rows; named views kept in the browser | Built | 2 | S8 |
| Runtime settings | Maintenance mode, announcement banner; read-only view of the deployment configuration: release flags, languages, sign-in providers, minimum application versions (ADR-0111) | Built | 2 | S9 |
| Passkeys | A passkey as the operator's second factor; a setting to refuse authenticator codes | Built | 2 | S10 |
| Rate limits | An account's current sign-in limit and its clearing are in Accounts. A general list of limited keys | Designed | 3 | project |
| Sign-ups switch | Pause new sign-ups (runtime setting `signups`) | Designed | 3 | project |
| Organization members | Remove a member, change a role on behalf of an organization | Designed | 3 | project |
| Support notes | Free-text notes of operators on an account or an organization. Free text about people needs the project's privacy decision (retention, access requests) | Designed | 2 | project |
| Approval by a second operator | ADR-0117 | Designed | 2 | project |
| View as (read-only) | ADR-0118 | Designed | 3 | project |
| Company single sign-on | ADR-0116 | Designed | 2 | project |
| Billing | A module slot and an external link to the payment provider's page of a customer (link templates, ADR-0191) | Designed | project | project |
| Push notifications, moderation, ads placements | A module each, following the recipe below | Designed | project | project |
| Large exports and bulk by filter | Written by a task to file storage; with preview, cap and cancel | Designed | 3 | project |
| Shared saved views | Views stored by the server and shared between operators | Designed | 3 | project |

Out, with the reason: merging accounts (destructive, and against ADR-0070); editing personal data on behalf (a path to take over an account; the account acts for itself through the emails support can send); downloading a stored file or an export's content (ADR-0117); editing legal pages and translations (reviewed files); charts (no time series in the API; a reporting tool on a read replica).

## Requirements

Access

- BKO-R1: The backoffice is served on its own address by its own process. The public application serves no operator route; the backoffice process serves nothing but the operator API under `/api/operator`, its health addresses and the backoffice's files. Each process refuses a request for a host name that is not its own, its health addresses apart.
- BKO-R2: Only an active operator can open a backoffice session. An account, whatever its organization roles, cannot; an invited or suspended operator cannot. A wrong email, a wrong password and a suspended operator receive the same answer. *(Changed: operators are a separate identity, ADR-0116.)*
- BKO-R3: A backoffice session requires a second factor at every sign-in. A session of the public application, or a bearer token, gives no access to the operator API, and an operator session none to the public API. The operator API never accepts the bearer transport of ADR-0107: its only credential is the operator cookie.
- BKO-R4: The first operator is created from the command line. In the backoffice nobody can change their own role, suspend or reactivate themselves, or reset their own access. The last active `lead` cannot be suspended or demoted, including when two changes arrive at once.
- BKO-R5: Suspending an operator, changing their role or resetting their access ends their sessions in the same transaction; the next request is refused.
- BKO-R6: A backoffice session expires after 30 minutes without activity and after 12 hours in any case. A sensitive operation requires a second-factor proof less than five minutes old; without it the API answers `403 step_up_required`.
- BKO-R7: Accepting an invitation requires the single-use link sent by email and the single-use enrollment code shown once to the inviter. An operator's password or factor is never reset by email: a `lead` or the command line resets, which starts a new invitation.
- BKO-R8: Five wrong passwords, second-factor codes or recovery codes for an operator within fifteen minutes refuse further attempts until the window ends; attempts on the public sign-in never count against an operator, nor the reverse.
- ~~BKO-R9: An account holding an active grant cannot delete itself and is not purged for inactivity; in the backoffice, blocking it, revoking its sessions, resetting its factor or starting its deletion requires the `lead` role.~~ (removed: operators are not accounts, so no account is protected or exempt; acting on an operator is BKO-R20)
- BKO-R44: Every request to the operator API must come from the backoffice's own pages (`Sec-Fetch-Site: same-origin`), reads included; no other origin is allowed by CORS. When `OPERATOR_ALLOWED_NETWORKS` is set, a request from outside those ranges receives `404`. Operations and exports are limited per operator (60 and 10 per minute by default).
- BKO-R52: A signed-in operator can change their own password, add and remove their own factors, generate new recovery codes and end their other sessions, each after a fresh proof. An operator cannot remove their last factor.
- BKO-R43: An operator can enroll a passkey and use it as the second factor. With `OPERATOR_FACTORS=passkey`, authenticator codes are refused at enrollment and at sign-in; recovery codes stay.

Permissions and trace

- BKO-R10: Every route of the operator API requires exactly one named capability, written in the OpenAPI document; an operator whose role lacks it receives `403` with the code `capability_required`, and a route declaring none fails a test.
- BKO-R11: Every operation requires a reason of 10 to 500 characters and writes its audit record in the same transaction, with the operator and the target; a refused attempt is written to the application's log.
- BKO-R12: Opening the page of an account, of an organization's members or of any record of a module marked as personal data writes an access event with the operator and the target's identifier, at most once per operator, target and hour; a search or list of such records writes one without its terms. If the event cannot be written, the page is not served.
- BKO-R13: No response of the operator API contains a password hash, a token, a second-factor secret, the content of a stored file, of an email or of an export, or the payload of a job or a webhook.
- BKO-R14: Each operation is one service function in the backend; the operator route and the command, where a command exists, only call it. The command line of each backend has at least the required set named in `contract/commands.md`, which includes: create the first operator, reset an operator's access, the diagnostics report, set maintenance mode. The FastAPI backend also keeps the full catalog of ADR-0074; the other backends need the required set only. *(A command for every operation in every backend was considered: BKO-Q20, BKO-D36.)*
- BKO-R23: Operators are told in their invitation and at each sign-in that their access is recorded.

Working with any backend, and growing

- BKO-R24: The backoffice uses nothing of the backend but the operator API. The same built backoffice passes its end-to-end journeys against every backend that passes the conformance suite, for the modules that backend announces.
- BKO-R25: The backoffice shows only the modules and operations that `GET /api/operator/manifest` announces. A module absent from the manifest has no navigation entry, no search result and no page; a backend whose contract version is too old for a module hides that module and says why on the health page. A backend other than the reference may lack modules: each missing one is a dated gap in `backend-<name>/conformance-gaps.toml` (ADR-0125), and sign-in, operators, accounts and health are never missing.
- BKO-R26: The backoffice shows only what the signed-in operator's capabilities allow; a direct link to something else shows a "not allowed" page.
- BKO-R27: A record's page offers exactly the operations named in the `available_operations` of its detail response. An operation refused at the call because the state changed (`409 operation_not_available`) shows the reason and reloads the record.
- BKO-R51: A module is added with the files of the recipe in "Adding an entity or an operation" and nothing else: no change to the resource layer, to the navigation code or to the generic tests. The `items` module is built that way, and an architecture check keeps a feature folder from importing another feature.
- BKO-R22: A project that wants no backoffice does not start its process, and nothing else changes.

Using it

- BKO-R28: Every list offers the search, filters and orderings its endpoint declares, with next and previous pages. Filters, ordering and position are in the page's address: copying the address gives another operator the same list. A named view (a list's address under a name) can be saved in the browser.
- BKO-R29: Every operation is run through one dialog that shows the target and the environment, asks for the reason and the operation's own fields, sends an `Idempotency-Key`, asks for the second factor when the API answers `step_up_required` and then retries, and shows the result or the refusal.
- BKO-R30: An operation that cannot be undone asks the operator to type the target's identifier or name. An operation that declares a preview shows what would happen (the counts) before the confirmation, and the preview changes nothing.
- BKO-R31: Operations declared safe for it can be run on up to 100 selected rows: one call per row with the same reason and one batch identifier, a progress display, a result per row, and a stop button. The batch identifier is in each audit record.
- BKO-R32: A list that declares it can be exported as CSV with its current filters and ordering: at most 10,000 rows, columns from an allow-list, cells protected against formula injection. An export requires its capability, a fresh proof and a reason, and is recorded.
- BKO-R34: A global search finds accounts by email or identifier and organizations by name or identifier, and opens any record from its pasted identifier. A command palette, opened by keyboard, reaches every screen the operator may see and the global search.
- BKO-R45: The environment's name and color are visible on every screen, and in every operation dialog. The versions deployed (backend name and version, contract version, backoffice build) are shown on the health page.
- BKO-R49: Every error shown to an operator carries the request identifier, which can be copied. Where link templates are configured, a record's page links to the external tool (traces, payment provider).
- BKO-R50: When the session ends (expiry, suspension), the interface returns to sign-in, and after sign-in comes back to the same address. An operation in progress is never replayed without the operator confirming again.

Modules

- BKO-R15: Accounts: search by email or identifier, including a sign-up or an email change still pending for an address; a page showing status, sign-in methods, open sessions (with their client names once sessions record one, MOB-S4), organizations and roles, recent sign-in events, audit activity, the state of the emails sent to the account (sent, failed, undeliverable address), the terms version accepted, and any deletion or export in progress.
- BKO-R16: Accounts: revoke all sessions; block and unblock; send again a pending sign-up or email-change email; send a password reset email (never set a password); start the deletion. Blocking and starting a deletion send the account an email.
- BKO-R41: Accounts: cancel a deletion that has not started its cleanup; clear the account's sign-in limit; start a data export, which is delivered to the account's own address and never shown to the operator, with an email to the account saying support started it.
- BKO-R17: Organizations: list and search; a page with members and roles, pending invitations, storage used and activity; appoint an owner to an organization that has none.
- BKO-R42: Organizations: start the deletion of an organization, after a preview of what it contains (members, items, files), a typed confirmation and a fresh proof; its owners are told by email. The personal organization of an account cannot be deleted this way.
- BKO-R35: Items: list across organizations with filters by organization, creator and date and a search in the title; a page with the item, its attachments' metadata and its activity; remove an item with a reason, recorded and visible in the organization's Activity page as done by support.
- BKO-R18: Jobs: list by status (failed first, then running jobs marked stalled) with their error; retry and cancel, with the semantics of ADR-0074; the scheduled tasks with their last run and result. A job's status is one of `pending`, `running`, `succeeded`, `failed`, `canceled`, whatever the backend's queue engine; `stalled` is a yes/no value on a running job whose worker is gone, not a status; a job's identifier is opaque text.
- BKO-R19: Health: the diagnostics report of ADR-0074 (database, migrations, queue, outbox, webhooks, stored files, rate limiter, runtime settings that no longer validate), partial when a part does not answer.
- BKO-R33: Dashboard: the counts of what needs attention, each a link to the filtered list behind it; the latest operator operations; the state of maintenance mode and of the announcement. Each count is bounded and a part that does not answer is shown as unknown, not as zero.
- BKO-R37: Emails: the outbox by state, template and date; an email's delivery events; send a failed email again where its template allows it (an email carrying a single-use link is never sent again as it was: the flow that made it is started again).
- BKO-R38: Webhooks: received events by provider, type and state; replay an event's processing, keeping its identity and duplicate protection (ADR-0066).
- BKO-R39: Files: file records by organization and state, with size and type, never the content or a link to it; run the reconciliation (a count); delete orphan objects after a preview of their number and dates.
- BKO-R36: Audit: `lead` can list every audit event filtered by operator, account, organization, action, target and date, and the sign-in events of accounts and operators; other roles see the events of the record they have open. Labels come from the action registry; the raw row is never shown.
- BKO-R20: Operators: list with role, status and last sign-in; invite, change role, suspend and reactivate, reset access, each sending the operator an email; a read-only page of roles and their capabilities; an operator with no sign-in for 90 days is flagged. All of it requires the `lead` role.
- BKO-R21: Runtime settings: view and change the declared settings. With maintenance mode on, the public API answers `503` with the code `maintenance` except for health, configuration and webhook reception; the web application, and the mobile application where a project has it, show a waiting screen, which they decide from the `maintenance` field of `GET /api/config`; the backoffice stays reachable.
- BKO-R40: Runtime settings: an announcement (level, text per enabled language, optional allow-listed link, start and end) is shown as a banner by the web application, and by the mobile application where a project has it, through the `announcement` field of `GET /api/config`, as plain text. The same screen shows, read-only, the release flags, enabled languages, sign-in providers and minimum application versions of the deployment.

Quality

- BKO-R47: Every action is reachable by keyboard; dialogs trap and return focus; status is never shown by color alone; the main screens pass an automated accessibility check (WCAG 2.2 level AA rules).
- BKO-R48: Every text of the interface is in the translation catalog; English is enabled, the French draft is kept with each English text; the language follows the browser and can be chosen.
- BKO-R53: Every request to the operator API carries, in its trace and log, the operator's identifier and the capability, never personal data; each operation is counted by name and result in the metrics.

## Constraints

- The accepted decisions: operations through services with an explicit operator context (ADR-0074); one permission function (ADR-0045); the audit log and its privileges (ADR-0077, ADR-0081); the API conventions (ADR-0060 to ADR-0069, ADR-0083); the serving rules (ADR-0082); the vocabulary, in which the person is an *operator* and "admin" is an organization role (ADR-0090); translation rules (ADR-0076); the frontend stack (ADR-0021 to ADR-0029, ADR-0042).
- The shared working assumptions: backends are interchangeable; the API contract is the meeting point; one PostgreSQL schema; `backoffice/` and `packages/` as folder names.
- The shared records for several backends: the committed files of `contract/` are the contract and every backend generates its documents (ADR-0120); the contract schema is `contract/schema.sql` and each backend migrates with its own tool (ADR-0121); one process interface, settings and commands (ADR-0123); the conformance suite in `conformance/` (ADR-0124); dated gaps for a backend that is behind (ADR-0125). ADR-0122 covers the authentication of accounts; operators are ADR-0116.
- No external account or service to develop and test.
- Only permissive and MPL-2.0 dependencies (ADR-0094).
- No release flag (BKO-D8): the backoffice is a separate process, started only where a deployment asks for it, and each slice delivers something complete.
- The operator sign-in and the operator API are contracts: their tests are approved before their code.

## Accepted records changed when this spec is approved

An accepted record is not rewritten (ADR-0005); where a new record changes part of one, the old record's status line says so.

| Accepted text | Change | By |
| --- | --- | --- |
| ADR-0074: a web administration interface is "not in the foundation" | A backoffice ships; the command line and its rules stay | ADR-0113 |
| ADR-0074: capabilities are "an explicit list" for one kind of operator | Capabilities grouped into operator roles | ADR-0117 |
| ADR-0045 and the glossary: `can(account, action, resource)` | The first argument is an actor: an account or an operator | ADR-0117 |
| ADR-0077: every operator code requires a reason | Access events (`access.*`) are a family of their own, with no reason; an index by target | ADR-0117 |
| ADR-0018: "GET never changes state", one exception | A second exception, on the operator API only: a read that writes its access event | ADR-0117 |
| ADR-0082: one combined interface and API artifact | The image holds a second built interface and a second entry point | ADR-0114 |
| ADR-0081: the application's role is used by the API and the worker | Also by the backoffice process; grants for the operator tables | ADR-0114 |
| ADR-0085: the list of limited operations | Limits for operator sign-in, second-factor attempts, operations and exports, under keys of their own | ADR-0114, ADR-0116 |
| ADR-0072: the package's public interface | It also exposes its primitives (password hashing, tokens) and a module of second-factor functions; it still knows no application table | ADR-0116 |
| ADR-0089 and the glossary: operational switches are "not defined by this foundation" | Runtime settings are defined; release flags unchanged | ADR-0119 |
| ADR-0029 and ADR-0104: one generated client | A second one, `packages/operator-api-client`, from the operator API's document, `contract/openapi-operator.json` | ADR-0115, ADR-0190 |

Not changed, because operators are a separate identity (ADR-0116): ADR-0017 (`auth_factors` stays unused), ADR-0018's session model (no audience), ADR-0079 and C08 (no account is exempt from deletion).

## Open questions

Ordered by the cost of a wrong default. A question that is no longer asked is struck.

| ID | Question | Default assumption | If wrong | Answer | Why |
|---|---|---|---|---|---|
| BKO-Q4 | Are operators a separate identity (their own tables and sign-in), or accounts holding a grant, with a session audience that keeps the two sides apart? | Separate identity (ADR-0116) | The alternative, an account holding an operator grant, brings its own rules (a session audience; an account with an active grant is exempt from self-deletion and from the inactivity purge) and changes to ADR-0017, ADR-0018, ADR-0079 and C08; slice S1 and the contract of every backend change | | |
| BKO-Q15 | Is the hybrid form right: generic reading of every entity, and never a generic edit form for operators? | Yes (ADR-0113) | Generic writes need generic write endpoints for operators in three backends; the administration frameworks of ADR-0115 become more attractive | | |
| BKO-Q16 | A resource layer of our own instead of an administration framework (shadcn-admin-kit on ra-core, react-admin)? | Our own layer (ADR-0115) | The operator API is shaped for the framework (page numbers with totals, free sorting) or an adapter is written per resource | | |
| BKO-Q1 | Does the foundation ship the backoffice by default, reversing ADR-0074's "decided per project"? | Yes: shipped, and simply not started by a project that does not want it | The spec and its records move to a project | | |
| BKO-Q17 | Must every backend (Nest.js, Rust) implement the whole operator API before it is called complete, or may it ship with fewer modules? | It may ship with fewer: the manifest hides what is missing (ADR-0191), and each missing module is a dated gap in `backend-<name>/conformance-gaps.toml` (ADR-0125). Sign-in, operators, accounts and health are the minimum | A stricter rule delays the other backends; a looser one makes the manifest pointless | | |
| BKO-Q3 | Is a second address (host name and certificate) per environment acceptable for the backoffice? | Yes | Serving it under a path of the public address gives up the separation of ADR-0114 | | |
| BKO-Q5 | Second factor: authenticator codes first, passkeys in a following slice, both built; passkeys recommended and a setting to refuse codes? | Yes (ADR-0116) | Passkeys only means no sign-in on a machine without an authenticator, so the development seed needs another path | | |
| BKO-Q6 | Are three operator roles (`support`, `operations`, `lead`) the right start, with the capabilities of ADR-0117? | Yes | Roles are a list in code: cheap to change before screens exist | | |
| BKO-Q18 | Approval by a second operator: designed only, or built in the scaffold and off by default? | Designed only (ADR-0117) | One more table, state and screens in each backend, in a late slice | | |
| BKO-Q19 | "View as" an account, read-only: designed only, or built? | Designed only (ADR-0118) | A new kind of public session in every backend and a banner in the web application | | |
| BKO-Q7 | May support start an account's data export (delivered to the account itself) and cancel a deletion? May it change an account's email or name? | Export and cancel: yes. Changing personal data: no | Each added action needs its capability, its audit code and a notice to the account | | |
| BKO-Q8 | Recording operator reads of personal data (an access event, once per hour and target): accepted? | Yes | Without it, "who looked at this account" has no answer | | |
| BKO-Q20 | The command line: a short required set per backend (`contract/commands.md`) instead of one command per backoffice operation, the full catalog of ADR-0074 staying on FastAPI only? | Yes (ADR-0190) | One command per operation, in each backend | | |
| BKO-Q9 | When does this start? | After the example feature (`items`) exists, on the FastAPI backend first: S1 to S5 then (organizations and the example entity exist); S6 and S7 as the parts they show exist (jobs, emails, files, webhooks); the rest after. The backend parts reach Nest.js and Rust as the last slices of those backends, and are declared gaps until then | Starting earlier means writing services for the backoffice first | | |
| BKO-Q13 | A database role of its own for the backoffice process, so that a compromised public process cannot touch the operator tables or the settings (ADR-0114)? | No: the two roles of ADR-0081 stay; the option is designed and can be turned on by a project | A third role, its password and its grants in every environment | | |
| BKO-Q21 | Is the scope right? In particular: items removal by support, organization deletion by operators, no support notes, no charts | As in the module table | A module moves between "built" and "designed" | | |
| BKO-Q10 | Which later area comes first: moderation, ads placements, push notifications, billing, support notes? | None is planned | The order of later specs changes | | |
| BKO-Q11 | Should the backoffice's interface be offered in French as well as English? | English enabled, the French draft maintained as everywhere | Nothing to build: enabling a language is configuration, after its review | | |
| BKO-Q14 | Which operator actions tell the account by email? | Blocking, starting a deletion, starting an export, an organization's deletion (to its owners); not revoking sessions | Each notice is a template and a translation | | |
| BKO-Q22 | Folder and names: `backoffice/`, `packages/operator-api-client`, document `contract/openapi-operator.json`, routes under `/api/operator`, cookie `__Host-operator-session`? | Yes | A rename before the first slice costs nothing; after, it touches three backends | | |
| BKO-Q23 | How long is the row of an invited operator who never accepts kept? ADR-0116 rule 1 says nothing of it, and the row holds a name and an address. | Kept until a decision: nothing removes it yet. Recommended: deleted when its last invitation is purged, 7 days after the expiry | One more purge and the right to delete in `operators`, in a revision of its own | | |
| ~~BKO-Q2~~ | ~~A generic browser of tables?~~ | (removed: answered by the generic read layer, ADR-0113) | | | |
| ~~BKO-Q12~~ | ~~Should operators be required to use a dedicated account?~~ | (removed: operators are a separate identity, BKO-Q4) | | | |

## Decisions

- BKO-D1 (by: agent, proposed, **P1**): a purpose-built backoffice, generic for reading and with a named operation for every change, through the HTTP API only; no table editor, no backend-specific admin, no external tool. Why: writes are where an administration tool is dangerous; reads are where it must be complete; three backends share only HTTP. ADR: ADR-0113
- BKO-D2 (by: agent, proposed, **P1**): its own address, served by a second entry point of the backend's image; no CORS; requests from its own pages only. Why: the most powerful routes are not served where the public can call them. ADR: ADR-0114
- BKO-D3 (by: agent, proposed, **P1**): a third application, `backoffice/`, on the web application's stack, with a small resource layer of the project's own; no administration framework. Why: the frameworks expect an API shape (page numbers, free sort, generic writes) the contract refuses on purpose. ADR: ADR-0115
- BKO-D4 (by: agent, proposed, **P1**): operators are a separate identity with their own tables, sessions and sign-in; a second factor always. Why: isolation by construction, in three backends, with no change to the accepted authentication records. The owner still decides (BKO-Q4). ADR: ADR-0116
- BKO-D5 (by: agent, proposed, **P2**; the trace of reads **P1**): capabilities per operator role in code, checked by `can()`; reads of personal data recorded as access events. Why: least privilege with no matrix to administer; an answer to "who looked". ADR: ADR-0117
- BKO-D6 (by: agent, proposed, **P2**): no acting as an account; read-only operator screens instead; a read-only "view as" designed for later. Why: no path by which an operator's request counts as the account's. ADR: ADR-0118
- BKO-D7 (by: agent, proposed, **P2**): a typed `runtime_settings` table for operational switches (maintenance, announcement); release flags and the minimum application version stay in configuration and are shown read-only. Why: a switch in seconds, with audit, and no new service. ADR: ADR-0119
- BKO-D8 (by: agent, proposed, **P3**): no release flag for the backoffice; a separate process and complete slices instead. Why: a flag may only hide routes, and tests run the production defaults (ADR-0089). ADR: none
- BKO-D9 (by: agent, proposed, **P1**): the operator API is a surface of its own under `/api/operator` with its own OpenAPI document; lists and details by resource, one `POST` route per named operation, with reason, `Idempotency-Key` and a fixed set of refusal codes. Why: a response written for operators, a border a test checks from outside, one shape every module copies. ADR: ADR-0190
- BKO-D10 (by: agent, proposed, **P1**): the backoffice learns the API's shape from the OpenAPI document at build time, the backend's modules and operations from a manifest endpoint, the operator's rights from the session, and what a record allows from `available_operations`. Why: one build serves three backends and every derived project. ADR: ADR-0191
- BKO-D11 (by: agent, proposed, **P2**): the command line is kept in each backend, in process, with a short required set; not one command per backoffice operation; not a client of the operator API. Why: it must work when the web does not and create the first operator. Made precise by BKO-D36. ADR: ADR-0190
- BKO-D12 (by: agent, proposed, **P2**): tables with TanStack Table v9 through shadcn/ui's Data Table pattern. Why: headless, the pattern shadcn/ui documents, sort and pages done by the server. Alternatives: AG Grid (commercial for the full version), MUI X (another kit). ADR: ADR-0115
- BKO-D13 (by: agent, proposed, **P2**): cursor pages on every operator list, no page numbers and no total; counts come from a bounded summary endpoint. Why: one list contract in three backends, no drift, no slow deep page. Alternative: offset for administration tables, which ADR-0060 allows by exception. ADR: ADR-0190
- BKO-D14 (by: agent, proposed, **P2**): bulk is the single operation run by the interface on up to 100 selected rows; CSV export is streamed by the server, 10,000 rows at most. Why: nothing more to implement per backend, and each row keeps its check and its audit record. Alternatives: bulk endpoints; bulk by filter as a task (designed). ADR: ADR-0190
- BKO-D15 (by: agent, proposed, **P2**): no chart library in the scaffold; shadcn/ui's Chart (Recharts) is the recorded choice for the project that adds one. Why: the API has no time series to draw. ADR: ADR-0115
- BKO-D16 (by: agent, proposed, **P2**): a command palette with shadcn/ui's Command (`cmdk`), and a global search endpoint. Why: keyboard access to everything; `cmdk` is copied in and can be replaced. ADR: ADR-0115
- BKO-D17 (by: agent, proposed, **P3**): named views kept in the browser's storage; date ranges with shadcn/ui's Calendar; no list virtualization; operation forms rendered from the generated zod schemas, no JSON-schema form library. Why: the smallest thing that works; each has a designed next step. ADR: ADR-0115
- BKO-D18 (by: agent, proposed, **P2**): both second factors built: authenticator codes with recovery codes first, passkeys next; passkeys recommended, a setting refuses codes. Why: codes work on any machine, passkeys resist phishing, and both can now be tested in every browser. ADR: ADR-0116
- BKO-D19 (by: agent, proposed, **P2**): company single sign-on for operators designed, not built. Why: it needs an external identity provider, which the foundation never requires. ADR: ADR-0116
- BKO-D20 (by: agent, proposed, **P2**): approval by a second operator designed with its place in the contract (`202 approval_required`), not built. Why: a team of one or two would be blocked; a team of five builds it without changing an operation. ADR: ADR-0117
- BKO-D21 (by: agent, proposed, **P2**): the safeguards of an operation are declared with it (reason always; fresh proof, typed confirmation, preview, bulk, notice where declared) and applied by one dialog. Support may start an export delivered to the account; nobody edits an account's personal data. Why: the safe path is the only path, and it is the same everywhere. ADR: ADR-0117
- BKO-D22 (by: agent, proposed, **P2**): the application's database role for the backoffice process by default; a third role designed as an option. Why: ADR-0081 stays as it is; the option is complete now that operators have their own tables. ADR: ADR-0114
- BKO-D23 (by: agent, proposed, **P2**): an optional network allow-list in the backoffice process (`OPERATOR_ALLOWED_NETWORKS`), empty by default. Why: a second layer any host can use, never the only one. Alternative: leave it entirely to the network. ADR: ADR-0114
- BKO-D24 (by: agent, proposed, **P2**): tests in four levels: unit and component tests with typed MSW handlers; the conformance suite for the operator API against each backend; Playwright journeys of the backoffice in full against the reference backend (FastAPI) in the merge queue; one smoke journey (one operator sign-in) against each other backend in the merge queue; the full Playwright run against each other backend nightly, not blocking. Why: the contract is proven per backend where it is cheap, and the interface once. Aligned by BKO-D33. ADR: ADR-0124 for the suite, ADR-0123 for CI
- BKO-D25 (by: agent, proposed, **P2**): the backoffice is built once and copied into each backend's image, served by that image's second entry point. Alternative: a separate static bundle behind a proxy that keeps one origin, allowed, not the default. Why: one artifact per backend, the origin rule holds by construction. ADR: ADR-0114
- BKO-D26 (by: agent, proposed, **P3**): translation as everywhere (Paraglide, English enabled, French draft); the language follows the browser, with a choice kept in the browser. ADR: ADR-0115
- BKO-D27 (by: agent, proposed, **P3**): WCAG 2.2 level AA as the target, an automated axe check in the end-to-end tests of the main screens. ADR: ADR-0115
- BKO-D28 (by: agent, proposed, **P3**): observability on the backend side only (operator identifier and capability on spans and logs, a counter per operation); the request identifier shown in every error; no telemetry sent from the browser. Why: ADR-0050 instruments the backend, and a handful of operators give no useful browser metrics. ADR: none
- BKO-D29 (by: agent, proposed, **P3**): no desktop shell and no mobile layout. Why: a browser is enough for a handful of operators, and a shell would change the origin rules. ADR: ADR-0114
- BKO-D30 (by: agent, proposed, **P3**): names: `/api/operator`, `packages/operator-api-client`, `contract/openapi-operator.json`, cookie `__Host-operator-session`, capabilities as `<module>.<verb>`. The folder is `contract/`, singular (BKO-D31). ADR: ADR-0114, ADR-0190
- BKO-D31 (by: agent, proposed, **P2**): the backoffice's contract data lives in the shared folder `contract/`, which belongs to no backend: the operator document `contract/openapi-operator.json`; the operator problem codes in `contract/problem-codes.json`; the stored formats of the TOTP secret and of the recovery codes in `contract/stored-formats.md`, with test vectors in `contract/auth-vectors.json`; the required commands in `contract/commands.md`; the settings (`OPERATOR_ALLOWED_NETWORKS` and the others) in `contract/settings.md`; the operator tables and `runtime_settings` in `contract/schema.sql`, created by each backend's own migration tool. Why: one folder and one set of names for every backend and every spec. ADR: ADR-0120, ADR-0121, ADR-0123
- BKO-D32 (by: agent, proposed, **P2**): every backend generates the operator document, in OpenAPI 3.1; none only serves the committed file. Two blocking gates in CI, after normalization (ADR-0120): the TypeScript client generated from a backend's document is identical to the one generated from `contract/openapi-operator.json`, and oasdiff reports no difference between the two documents. The generator (`@hey-api/openapi-ts`) looks stalled: it stays, isolated in `packages/operator-api-client` and `packages/api-client`, re-checked when the first package is created, with Orval as the candidate replacement. Why: a derived project that keeps another backend must still produce its contract. ADR: ADR-0120, ADR-0190
- BKO-D33 (by: agent, proposed, **P2**): the operator part of the conformance suite is TypeScript with Vitest, in `conformance/` at the root, black-box against each backend's image. Its cases are named `CONF-OPS-NNN`, never renumbered. What HTTP cannot see (expiry with a controlled clock, a concurrent change, spans) is a named case `CASE-OPS-NNN` of `contract/behavior-cases.md`, proven by each backend's own test. Runs: the suite on every pull request for the backends a change touches (a change in `contract/` or `conformance/` touches all); in the merge queue, the backoffice's Playwright journeys in full on the reference backend and one smoke journey (one operator sign-in) on each other backend; nightly, the full Playwright run on each other backend, not blocking. Alternatives: HTTP tests written in a language-neutral format; a smoke journey of three steps on each other backend. ADR: ADR-0124, ADR-0123
- BKO-D34 (by: agent, proposed, **P1**, owner decides): the hybrid form stays, and the reference backend never waits. A backend other than FastAPI may ship fewer modules: the manifest announces what it has, and each missing module is declared in `backend-<name>/conformance-gaps.toml` with a reason and an end date. Minimum for a backend that offers the backoffice: sign-in, operators, accounts, health (and the read route `GET /api/operator/audit-events`, which the conformance suite needs). Why: every operator route is implemented by each backend, and this keeps that cost from delaying a backend or the reference. A backend with gaps past their end date is not offered in `docs/starting-a-project.md`. ADR: ADR-0113, ADR-0191, ADR-0125
- BKO-D35 (by: agent, proposed, **P2**): in the operator API a job's status is one of `pending`, `running`, `succeeded`, `failed`, `canceled` (the words of ADR-0052, plus `canceled`). `stalled` is a boolean on a running job whose worker is gone, not a status. A job identifier is opaque text. Each backend maps its engine's words to these. Alternative: a list of the operator API's own (`queued`, …) with `stalled` as a status. ADR: ADR-0190
- BKO-D36 (by: agent, proposed, **P2**): the FastAPI backend keeps its full command catalog (ADR-0074). The Nest.js and Rust backends need only the required set of `contract/commands.md`; for the backoffice that is: create the first operator, reset an operator's access, set maintenance, diagnostics. The operator API is the complete operations surface. This makes BKO-D11 precise. Alternative: the catalog of ADR-0074 in every backend. ADR: ADR-0190, ADR-0123
- BKO-D37 (by: agent, proposed, **P2**): the backoffice starts once the example feature (`items`) exists and is built on FastAPI first. Its backend parts come to Nest.js and Rust as the last slices of those backends, and are declared gaps until then. ADR: none
- BKO-D38 (by: agent, proposed, **P2**): the operator API never accepts the bearer transport of ADR-0107. The mobile application's maintenance screen and announcement read `GET /api/config`, as the web application's do; mobile needs no operator route. ADR: ADR-0116, ADR-0119
- BKO-D39 (by: agent, proposed, **P2**): no backend has a "session audience". Operator sign-in is a small module beside the authentication module of each backend (`packages/auth/` in Python, `packages/auth-nest/`, the crate `auth` in Rust) and uses its primitives and pure second-factor functions. ADR-0116 covers operators; ADR-0122 covers accounts only. ADR: ADR-0116
- BKO-D40 (by: agent, proposed, **P3**): licenses brought by the operator sign-in libraries of a backend (TOTP, passkeys) are added to ADR-0094's list with that backend's first lockfile, as dated amendments. A desktop application later is a shell around the web application; the backoffice gets none (BKO-D29). ADR: ADR-0116, ADR-0114
- BKO-D41 (by: agent, proposed, **P2**, from S1): the formats ADR-0116 leaves to the contract. An authenticator code is TOTP with a 20-byte secret, HMAC-SHA-1, six digits and 30 seconds, the values every authenticator application reads. The secret is encrypted with AES-256-GCM, the factor's identifier as additional data; its key identifier is the first 8 bytes of the SHA-256 of the key. A recovery code is 15 random bytes in base32, stored as a plain SHA-256. Why: an encrypted secret copied to another operator's row cannot be read, a key identifier computed from the key cannot be configured wrong, and 120 random bits need no slow hash (ASVS 5.0 asks for one under 112 bits). Alternatives: SHA-256 or eight digits, which some applications ignore; an identifier chosen in the settings; a shorter recovery code under Argon2id, easier to type but ten slow hashes to check one code. In Python, AES-GCM comes from `cryptography`, which authlib and joserfc already installed and the package now declares, since the standard library has none. The formats, to the byte, are in `contract/stored-formats.md`. ADR: ADR-0116
- BKO-D42 (by: agent, proposed, **P2**, from S1): what the operator tables and `operators create` settle. (1) The ten recovery codes are one `operator_factors` row that holds the hashes not used yet; an authenticator is unconfirmed while it has no accepted step. (2) The application role receives only the rights the code uses, in a revision of its own; each later part adds its own. (3) The enrollment code has the form and the hash of a recovery code, and both secrets of an invitation expire after 24 hours. (4) `operators create` invites any operator, not only the first; an address already used is refused whatever the operator's status. It prints the enrollment code once, the only secret a command prints, and never the link. (5) The link starts with a new setting, `APP_BACKOFFICE_URL`; without it the command refuses. (6) The audit code is `ops.operator_invited`, in the form of the codes already written (`ops.account_blocked`), where ADR-0116 rule 14 and the table of the Operators module, below, write a family `ops.operator.*`; the backoffice's invitation writes the same code (ADR-0117 rule 4). (7) An expired operator session is deleted by the first daily purge a day after its expiry, where ADR-0116 rule 1 says at expiry: it is refused from its expiry, since expiry is checked when it is read. Why: one row is replaced in one statement when a code is used; a right nobody uses is a risk; one form of code needs one set of vectors; a daily purge cannot run at the instant of each expiry, and the registry counts in whole days. Alternatives: one row per recovery code; every right at once; a command that refuses once an operator exists, which leaves no way in when the first invitation is lost; printing the link too, which puts both secrets in one place; renaming the codes already written, impossible in an append-only log. ADR: ADR-0116, ADR-0074, ADR-0081
- BKO-D43 (by: agent, proposed, **P2**, from S1): the fixed authenticator secret is a setting, `APP_OPERATOR_FIXED_TOTP_SECRET`, refused by every production start, and `operators totp-code` prints its current code. ADR-0124 rule 2 asks for two things one process cannot do: the suite's target runs in production settings, and a backend refuses this secret in production. So the secret is not in `contract/conformance.env`, which the production processes of the stack read, but on a process of `infra/e2e/conformance.yml` that runs as `development`, as those that sign in through the mock provider already do. A process that names no environment is a production one and refuses it too. `operators create` does not change: it invites, and writes no factor; the part of S1 that accepts an invitation gives the operator the fixed secret in place of a random one when the setting is set. The texts that say otherwise are read through this decision: ADR-0124 rules 2 and 8, ADR-0116 ("Tests need an operator"), ADR-0123 rule 2, CTR-R21, CTR-R25, and the row of S1 in this spec. Left open for the part of S1 that adds the first operator route: whether the suite calls it on a `development` process with the fixed secret, which gives up production's checks on that process (the session cookie, the secrets with no default), or on a production process, where it reads the random secret that enrollment shows the operator and computes the codes itself. Why: a published secret accepted in production would let anyone pass the second factor, so no switch turns the refusal off. Alternatives: a variable that says "these are the conformance settings" and lets production accept the secret, one mistake away from a real deployment; the whole suite outside production settings, which would stop testing what is deployed; writing the factor when the operator is created, before they prove they hold it. ADR: ADR-0116, ADR-0124, ADR-0080
- BKO-D44 (by: agent, proposed, **P2**, from S1): how an invited operator enrolls. (1) Three calls: the acceptance takes both secrets and the password; the authenticator is then shown, and shown again if asked; a first code of it confirms, activates the operator and shows the recovery codes once. (2) Between the first and the last, the browser holds an enrollment, not a session: the cookie `__Host-operator-enrollment`, with the attributes of ADR-0114, opens the two addresses of the authenticator and nothing else, for 30 minutes. The operator stays `invited`, so a password alone never signs in. (3) No column is added: the acceptance replaces the link's hash in `operator_invitations.token_hash` by the hash of the enrollment's token. (4) One refusal, `invalid_invitation`, whichever secret is wrong, used or expired. (5) An enrollment left unfinished needs a new invitation: both secrets are used up by the acceptance, as BKO-R7 asks; `operators reset`, when it is built, must also end an open enrollment and remove its password. (6) The authenticator secrets are encrypted with one key, `APP_OPERATOR_TOTP_KEY`; the backoffice process refuses to start in production without it. Reading with several keys, for a rotation, waits for the need. (7) The audit codes are `access.operator_invitation_accepted` and `access.operator_enrolled`, in the form of the codes already written, where ADR-0116 rule 14 writes `access.operator.*`; they carry no reason, since the operator acts on their own access. The refused attempts of an enrollment, which that rule also asks to record, come with the attempt limits, in a later part of S1: recorded without a limit, anyone holding a link could fill the log. (8) The question BKO-D43 left open: the conformance suite calls a production process and computes the codes from the secret the enrollment shows, as an authenticator application does. (9) The two addresses of the authenticator answer `401 operator_session_required` when no enrollment is open: on them the code means "no valid operator credential for this route", and a client does the same thing, start again from the invitation or the sign-in. A code of its own, `enrollment_required`, was the alternative. Why: a page reloaded or a code mistyped must not cost the person a new invitation, and a short-lived cookie that opens two addresses gives that without a session before the second factor (BKO-R3). Alternatives: one call that takes everything, where the server must show a secret before it knows who asks; a session marked as incomplete, which every later route would have to refuse; a table or a column for enrollments, for a state that lives 30 minutes. ADR: ADR-0116, ADR-0114, ADR-0124
- BKO-D45 (by: agent, proposed, **P2**, from S1): how an operator signs in. (1) The sign-in held between the password and the second factor (ADR-0116 rule 8) is a row of a sixth table, `operator_pending_sign_ins`, where rule 1 lists five: a token's hash, the operator and an expiry, purged a day after it. The browser carries the token in a cookie of its own, `__Host-operator-sign-in`, which opens the second step and nothing else. (2) Wrong credentials answer `401 unauthenticated`, as for an account; everything that needs a pending sign-in or a session answers `401 operator_session_required`; a wrong code answers `403 incorrect_second_factor` and the right one can follow. (3) The second step names the kind of code (`totp` or `recovery_code`): the server never guesses. (4) A sign-in ends the session the same browser had, and no other. (5) Two settings shorten the session and cannot lengthen it (rule 10), `APP_OPERATOR_SESSION_IDLE_LIFETIME_SECONDS` and `APP_OPERATOR_SESSION_ABSOLUTE_LIFETIME_SECONDS`. (6) The audit code is `access.operator_signed_in`, in the form of the codes already written, with the factor used as its one detail; a sign-out writes no event, since rule 14 does not ask for one. (7) Left to later parts, and not built: the refused attempts, limited and audited (BKO-R8); and the email that tells the operator of a new sign-in (rule 14), which no part of S1 names yet: it is to be added to the plan before the backoffice is opened to anyone. (8) What changes a password or resets an access must also delete the operator's pending sign-ins. Why: the server holds the pending sign-in, so it can end it, and no reader of `operator_sessions` can take it for a session (BKO-R3). Alternatives: a session marked as incomplete, which every later route would have to refuse; an encrypted value in the cookie with no row, which the server cannot end, and whose format every backend would share; the password sent again with the code, which keeps it in the page and checks it twice. ADR: ADR-0116, ADR-0114

## Rejected alternatives

- Named operations only, every screen by hand: rejected because completeness would be paid screen by screen (ADR-0113).
- Generic create, update and delete for operators: rejected because the rules, the reason and the audit would have to be enforced field by field (ADR-0113).
- A model administration of one backend (sqladmin, starlette-admin, Django admin, AdminJS): rejected because it exists for one backend at most and writes to tables without the services (ADR-0113).
- A tool connected to the database (Directus, Forest Admin, NocoDB): rejected because it bypasses the API, and for its license or price (ADR-0113).
- A low-code builder over the API (Appsmith, Retool, ToolJet, Budibase): rejected because screens live outside the repository and audit and roles are paid features (ADR-0113).
- An administration framework (react-admin, shadcn-admin-kit on ra-core, Refine): rejected because its data provider expects page numbers, free sorting and generic writes, loses the generated types, and (Refine) is no longer its company's main effort; shadcn-admin-kit is the written exit (ADR-0115).
- An interface generated from the OpenAPI document, or described by the server at run time: rejected because a generated screen does not know what an operation means, and three backends would maintain an interface protocol (ADR-0115, ADR-0191).
- The same process and address as the public application; a static bundle calling the public API's address; a separate service and repository: rejected because of a shared origin, a cross-origin cookie, or duplicated rules (ADR-0114).
- Operators as accounts with a grant and a session audience; identity delegated to a provider only; a flag on the account: rejected because of the rules needed to keep the two sides apart in three backends, an external service, or access with no history (ADR-0116).
- One all-powerful level; roles edited in the database; a policy engine: rejected because of no least privilege, a matrix editable from the interface it protects, or a dependency for thirty names (ADR-0117).
- A separate access-log table, application logs only, a reason before each view: rejected because of a second log to build, a log that is not queryable by account, or reasons that become noise (ADR-0117).
- Full impersonation; a read-only "view as" built now: rejected because of actions attributed to the wrong person, or a new session kind in every backend for a small remaining need (ADR-0118).
- Environment variables only, a feature-flag service: rejected because a switch would need a deployment, or a new service for a handful of values (ADR-0119).
- Reusing the public routes for operators; one generic operations endpoint; GraphQL: rejected because of one schema for two audiences, lost types, or a second API technology (ADR-0190).
- Page numbers (offset) for operator lists; bulk endpoints; CSV built in the browser: rejected because of a second list contract, more endpoints per backend, or an export that escapes the audit (ADR-0190).
- One command line for all backends as a client of the operator API: rejected because it fails when the API is down and cannot create the first operator (ADR-0190).

## Adding an entity or an operation

The recipe a derived project follows. The example is an entity `invoices` with one operation, "void an invoice". File names are those of the FastAPI backend; the Nest.js and Rust backends have the same steps in their own layout.

**In the backend.**

| Step | File | What |
| --- | --- | --- |
| 1 | `features/invoices/service.py` | The read functions for operators (list with its allowed filters and orderings, detail) and `void_invoice(actor, invoice_id, reason)`. They take the actor; the operation writes its audit event in its transaction |
| 2 | `platform/operators/capabilities.py` | The capabilities `invoices.read` and `invoices.manage`, and their place in the roles |
| 3 | `platform/audit/` action registry | The code `ops.invoice.voided`, its allowed detail fields, its label |
| 4 | `features/invoices/operator_schemas.py` | The response schemas written for operators (an allow-list of fields) and the operation's input |
| 5 | `features/invoices/operator_router.py` | `GET /api/operator/invoices`, `GET /api/operator/invoices/{id}` (with `available_operations`), `POST /api/operator/invoices/{id}/void`; each declares its capability; the operation declares its name and flags (sensitive, preview, bulk) |
| 6 | The operator module registry | The module `invoices` (and whether it holds personal data), so the manifest announces it |
| 7 | `mise run generate:contract`, then `mise run generate:client` (both take the list of documents, CTR-R7; the operator document is one entry) | The OpenAPI document `contract/openapi-operator.json` and `packages/operator-api-client` are regenerated |
| 8 | `tests/integration/features/invoices/` | The operation's own tests: its rule, its audit event, its refusal when the state does not allow it |

Nothing to write for: the capability check, the missing-reason check, the audit-presence check, the secret scan, the idempotency check. The generic tests of the conformance suite (`conformance/`) read the document and cover the new routes by themselves. If one fails, a declaration is missing.

**In the backoffice.**

| Step | File | What |
| --- | --- | --- |
| 9 | `backoffice/src/features/invoices/resource.ts` | `defineResource({ name: "invoices", module: "invoices", list: {...}, detail: {...}, operations: [...] })`: the generated query options, the columns, the filters' schema, the default ordering, the detail sections, the operations with their generated input schemas |
| 10 | `backoffice/src/routes/invoices/index.tsx` and `$invoiceId.tsx` | Two route files, a few lines each: the search-parameter schema and `ResourceListPage` or `ResourceDetailPage` |
| 11 | `backoffice/src/features/registry.ts` | One line adding the resource: navigation, command palette and identifier lookup follow |
| 12 | `backoffice/messages/en.json` and `fr.json` | Labels of the columns, filters and operations |
| 13 | `backoffice/src/features/invoices/resource.test.tsx` | The list renders its columns from a typed MSW answer; the operation dialog sends the reason and the input |

An operation alone, on an existing resource, is steps 1, 2, 3, 5, 7, 8, then one entry in the resource's `operations` and its labels. A custom screen replaces step 9's generic parts where needed (ADR-0115, rule 3 of the layer).

The recipe is also an agent skill, `.agents/skills/add-backoffice-module/SKILL.md`, and `backoffice/AGENTS.md` points to it. The `items` module is its worked example.

## Slices

Feature flag: none — see BKO-D8

| Slice | Behavior | Requirements | Safe on main | PR | Report | Status |
|---|---|---|---|---|---|---|
| BKO-S1 | Operator identity in the backend: the operator tables; second-factor functions in the authentication package (authenticator codes, recovery codes); the sign-in contract under `/api/operator/auth` (invitation, password, second factor, fresh proof, session, sign-out, own password and factors); attempt limits; the commands that create the first operator and reset an operator's access (`operators create` and `operators reset`, named in `contract/commands.md`) and, only in development or under `contract/conformance.env`, `operators totp-code`; under `contract/conformance.env` the backend accepts a fixed TOTP secret for the operator the suite creates, and a start-up check refuses this setting in production; the stored formats of the TOTP secret and recovery codes in `contract/stored-formats.md` with vectors in `contract/auth-vectors.json`; the operator tables in `contract/schema.sql`; the first pages of the operator API's document (`contract/openapi-operator.json`) and the first `CONF-OPS` cases of the conformance suite | BKO-R2, BKO-R3, BKO-R6, BKO-R7, BKO-R8, BKO-R52 | Usable alone: an operator is created and signs in over HTTP; no process serves it publicly yet | | [report](../reports/BKO/S1_2026-12-24-0212Z_none_operator-second-factor-functions.md), [report](../reports/BKO/S1_2026-12-24-1916Z_none_operator-first-operator-command.md), [report](../reports/BKO/S1_2026-12-24-2022Z_none_operator-conformance-code.md), [report](../reports/BKO/S1_2026-12-24-2140Z_none_operator-invitation-acceptance.md), [report](../reports/BKO/S1_2026-12-24-2343Z_none_operator-sign-in.md) | in review |
| BKO-S2 | The backoffice process and address in the backend (second entry point, host check, cookie, headers, own-pages rule, optional network list); `backoffice/` with invitation, sign-in, second factor, the recording notice, the environment band and an empty home; `packages/operator-api-client`; the image build and the end-to-end stack's second address; `GET /api/operator/config` | BKO-R1, BKO-R3, BKO-R22, BKO-R23, BKO-R24, BKO-R44, BKO-R45, BKO-R48, BKO-R50 | Usable alone: a sign-in that ends on an empty home | | none | todo |
| BKO-S3 | Capabilities, roles and `can()` with an operator; the operation frame (reason, audit, idempotency, fresh proof, refusal codes) and its generic tests, with the read route `GET /api/operator/audit-events` those tests use; the manifest and the session's capabilities; the operation dialog; the Operators module, the first list and the first operations; own profile screens | BKO-R4, BKO-R5, BKO-R10, BKO-R11, BKO-R13, BKO-R14, BKO-R20, BKO-R25, BKO-R26, BKO-R27, BKO-R29, BKO-R30, BKO-R53 | Usable alone: operators are managed from the backoffice | | none | todo |
| BKO-S4 | Accounts: search, page, access events, the account operations; the resource layer extracted from the operators list and the accounts list (list page, detail page, filters in the address) | BKO-R12, BKO-R15, BKO-R16, BKO-R28, BKO-R41, BKO-R47, BKO-R49 | Usable alone | | none | todo |
| BKO-S5 | Organizations and items; the recipe, its agent skill and the architecture check; items as the worked example | BKO-R17, BKO-R35, BKO-R42, BKO-R51 | Usable alone | | none | todo |
| BKO-S6 | Dashboard, health and jobs; the summary endpoint | BKO-R18, BKO-R19, BKO-R33 | Usable alone | | none | todo |
| BKO-S7 | Emails, webhooks, files and storage | BKO-R37, BKO-R38, BKO-R39 | Usable alone; a module whose base part does not exist yet is left out of the manifest | | none | todo |
| BKO-S8 | Audit explorer; global search and command palette; CSV export; bulk operations; named views | BKO-R31, BKO-R32, BKO-R34, BKO-R36 | Usable alone | | none | todo |
| BKO-S9 | Runtime settings: maintenance mode with its waiting screen and the announcement banner, in the web application and in the mobile application if it exists by then (both read `GET /api/config`); the read-only deployment configuration | BKO-R21, BKO-R40 | Usable alone | | none | todo |
| BKO-S10 | Passkeys as a second factor, and the setting that refuses authenticator codes | BKO-R43 | Usable alone | | none | todo |

### Slicing rationale

The order follows trust, then value. S1 is who an operator is and how they prove it, in the backend only: it is a contract gate, tests approved before code, and the first pages of the conformance suite that the other backends will run. S2 is the place they sign in: the simplest complete path of the backoffice, a sign-in that ends on an empty home, which proves the separate process, address, cookie and build before any screen depends on them. S3 sets the pattern of every operation on the module that needs it first: until S3 operators are managed from the command line, after it from the backoffice. S4 is the first module about customers and the moment the resource layer is extracted, from two real lists and not before (ADR-0047). S5 proves that a module is cheap by adding two, and writes the recipe from what was just done. S6 to S9 are modules independent of each other; they can be reordered, and each is left out of the manifest until its base part exists. S10 stands alone.

Each slice leaves `main` releasable: the public application never serves an operator route, a deployment that does not start the backoffice process is unchanged, and a module that is not built is not announced.

The backoffice starts once the example feature (`items`) exists and is built on the FastAPI backend first (BKO-D37). For the Nest.js and Rust backends, the same slices are the order of implementation of the operator API; the interface work is not repeated. That work is the last slice of each of those backends (NEST-S9, RUST-S9), after their public API; until then the whole operator API is a declared gap of that backend. A backend offers the backoffice once it has the minimum set (sign-in, operators, accounts, health: S1 to S4 and the health part of S6) and announces the rest as it implements it, each missing module being a dated gap (BKO-D34, BKO-Q17).

## Contracts

**The operator API** (ADR-0190). Document: `contract/openapi-operator.json`, in OpenAPI 3.1, generated by every backend and committed from the reference backend; client: `packages/operator-api-client`. Two gates: the client generated from a backend's document is identical to the one generated from the committed file, and oasdiff reports no difference after normalization (ADR-0120). Paths below are under `/api/operator`. Lists take `cursor`, `limit`, `sort` and the filters shown; every operation takes `reason` and `Idempotency-Key`. "Access" means the read writes an access event. * marks a sensitive operation (fresh proof).

Session and discovery (S1 to S3)

| Endpoint | Capability | Notes |
| --- | --- | --- |
| `GET /config` | none (before sign-in) | Product name, environment name and color, languages, accepted factors, link templates |
| `POST /auth/invitations/accept` | none | Link token, enrollment code, new password; opens an enrollment, not a session |
| `POST /auth/sign-in`, `POST /auth/sign-in/factor` | none | Two steps; the second opens the session; limited (ADR-0085) |
| `POST /auth/factors/totp`, `POST /auth/factors/totp/confirm`, `DELETE /auth/factors/{id}`, `POST /auth/recovery-codes` | own session, fresh proof | Own factors; during enrollment, the pending enrollment stands for the session |
| `POST /auth/factors/passkey/options`, `.../verify`; `POST /auth/sign-in/passkey/options`, `.../verify` | as above | S10 |
| `POST /auth/step-up` | own session | The fresh proof |
| `POST /auth/password` | own session, fresh proof | Change own password |
| `GET /auth/session`, `POST /auth/sign-out`, `GET /auth/sessions`, `POST /auth/sessions/revoke-others` | own session | Operator, role, capabilities, expiry, age of the fresh proof |
| `GET /manifest` | any operator | ADR-0191 |
| `GET /summary` | `health.read` | Bounded counts for the dashboard (S6) |
| `GET /search?q=` | `search.use` | Accounts, organizations, and a record by identifier; results limited to what the operator may read; access event without terms (S8) |

Modules

| Module (slice) | Reads | Operations (capability; audit code family) |
| --- | --- | --- |
| Operators (S3) | `GET /operators`, `/operators/{id}` (`operators.read`) | `POST /operators/invite`*, `/operators/{id}/change-role`* (`If-Match`), `/suspend`*, `/reactivate`*, `/reset-access`* (all `operators.manage`; `ops.operator.*`) |
| Accounts (S4) | `GET /accounts` (`q`, `status`, `created_after`, `created_before`), `/accounts/{id}`, `/pending-registrations?email=`, `/sessions?account_id=`, `/auth-events?account_id=` (`accounts.read`; access) | `/accounts/{id}/revoke-sessions` (bulk), `/resend-pending-email`, `/send-password-reset`, `/clear-sign-in-limit`, `/request-export` (`accounts.support`); `/block`*, `/unblock`, `/request-deletion`* (typed confirmation), `/cancel-deletion` (`accounts.manage`); `ops.account.*` |
| Organizations (S5) | `GET /organizations` (`q`, `has_owner`), `/organizations/{id}`, `/memberships?organization_id=`, `/invitations?organization_id=` (`organizations.read`; members: access) | `/organizations/{id}/appoint-owner`*, `/request-deletion`* (preview, typed confirmation) (`organizations.manage`; `ops.organization.*`) |
| Items (S5) | `GET /items` (`organization_id`, `created_by`, `q`, dates), `/items/{id}` (`items.read`) | `/items/{id}/remove`* (`items.remove`; `ops.item.removed`, visible to the organization) |
| Health (S6) | `GET /health` (`health.read`) | none |
| Jobs (S6) | `GET /jobs` (`status`, `stalled`, `task`, dates), `/jobs/{id}`, `/scheduled-tasks` (`jobs.read`) | `/jobs/{id}/retry` (bulk), `/jobs/{id}/cancel` (bulk) (`jobs.manage`; `ops.job.*`) |
| Emails (S7) | `GET /emails` (`state`, `template`, `account_id`, dates), `/emails/{id}`, `/undeliverable-addresses` (`emails.read`; access when filtered by account) | `/emails/{id}/send-again` (bulk) (`emails.manage`; `ops.email.*`) |
| Webhooks (S7) | `GET /webhook-events` (`provider`, `state`, dates), `/webhook-events/{id}` (`webhooks.read`) | `/webhook-events/{id}/replay` (bulk) (`webhooks.manage`; `ops.webhook.*`) |
| Files (S7) | `GET /files` (`organization_id`, `state`, dates), `/files/{id}`, `/storage/reconciliation` (last result) (`files.read`) | `/storage/reconcile`, `/storage/delete-orphans`* (preview) (`files.manage`; `ops.storage.*`) |
| Audit (S8) | `GET /audit-events` (`actor_type`, `actor_id`, `organization_id`, `action`, `target_type`, `target_id`, dates; a date range of 31 days at most per request) (`audit.read_all`); the same list filtered by one target (`audit.read`). The conformance suite reads audit events through this route on every backend (ADR-0124), so the route itself arrives with the operation frame (S3) and is never a gap; the explorer screen is S8 | none |
| Export (S8) | — | `POST /<resource>/export`* for accounts, organizations, items, jobs, emails, audit events (`<module>.export`; `ops.export.created`) |
| Runtime settings (S9) | `GET /runtime-settings`, `/runtime-settings/{key}`, `/deployment-configuration` (`settings.read`) | `/runtime-settings/{key}/set`* (`If-Match`) (`settings.write`; `ops.setting.changed`) |

Shapes common to several resources: a job is `{id, status, stalled, created_at}`, the four fields every surface that shows a job has, plus the operator API's own `{task, attempts, started_at, finished_at, error: {type, trace_id}}`, with `status` one of `pending`, `running`, `succeeded`, `failed`, `canceled`, whatever the queue engine of the backend; `stalled` is a boolean, true only for a `running` job whose worker is gone; `id` is opaque text (an integer in one engine, a UUID in another); an email is `{id, template, state, account_id, created_at, sent_at, events[]}` with no address in a list and no body anywhere; a file is `{id, organization_id, state, size, content_type, created_at}`.

**Other contracts.**

- Tables (S1): `operators`, `operator_credentials`, `operator_factors`, `operator_sessions`, `operator_pending_sign_ins` (BKO-D45), `operator_invitations`; (S9): `runtime_settings`. They are part of the contract schema, `contract/schema.sql`: the same in every backend, created by each backend's own migration tool and compared in CI (ADR-0121); each with its retention entry (ADR-0079) and its grants (ADR-0081). An index of `audit_events` by target (S4).
- Stored formats (S1): how the TOTP secret is protected (encryption, key identifier) and how recovery codes are hashed, to the byte, in `contract/stored-formats.md`, with test vectors in `contract/auth-vectors.json`; the `ops.*` and `access.*` audit codes and the value shapes of `runtime_settings` are in the same file.
- The authentication package (S1; `packages/auth/` for FastAPI, `packages/auth-nest/`, the crate `auth` for Rust): the public second-factor functions and the exposed primitives (ADR-0116, ADR-0072). No session audience anywhere: operator sign-in is its own small module beside it.
- `can(actor, action, resource)`, the capability list and the operator roles (S3); the `ops.*` and `access.*` audit codes, added by the slice of each module.
- Problem codes (S1 to S3): `operator_session_required`, `capability_required`, `step_up_required`, `operation_not_available`, `last_lead`; `approval_required` reserved; (S9) `maintenance` on the public API, and the `maintenance` and `announcement` fields of `GET /api/config` (their content is in ADR-0119), read by the web and the mobile applications. The codes are entries of `contract/problem-codes.json`.
- The second entry point of each backend's image, its accepted host names, its cookie, its health addresses (S2).
- Settings (S2), listed in `contract/settings.md` with their types and defaults: `OPERATOR_HOSTS`, `OPERATOR_ALLOWED_NETWORKS`, `OPERATOR_FACTORS`, `OPERATOR_TOTP_KEY`, the environment's name and color, the link templates.
- The resource layer's public interface in `backoffice/src/lib/resource/` (S4): `defineResource` and the page components.
- Commands of the operations command line, named in `contract/commands.md` (names, arguments, exit codes, `--json` shape). Required in every backend: create the first operator (`operators create`) and reset an operator's access (`operators reset`) (S1), diagnostics (S6), set maintenance (S9); `operators totp-code` exists only in development and tests (S1, BKO-D43). The full catalog of ADR-0074 is the FastAPI backend's only, built with production readiness (the operations command line), not by a slice of this spec.
- The conformance suite's operator part (from S1): TypeScript with Vitest, in `conformance/`, black-box against each backend's image; cases named `CONF-OPS-NNN`. Rules HTTP cannot see are cases `CASE-OPS-NNN` of `contract/behavior-cases.md`, each proven by a test of each backend. The suite's two helpers exist in every backend that has the operator module: the command that creates an operator, and `GET /api/operator/audit-events` (ADR-0124); before a backend's operator slice, the cases that need them are declared gaps (ADR-0125).
- Gaps: `backend-<name>/conformance-gaps.toml` lists the operator modules and cases a backend does not have yet, each with a reason and an end date; the manifest of that backend announces the same set (ADR-0125, ADR-0191).

## Test plan

Levels: unit (pure rules, components with MSW), integration (a backend's own tests against a real database; where the rule is a named case, the test carries its `CASE-OPS-NNN` identifier and exists in each backend), conformance (black-box HTTP, TypeScript with Vitest in `conformance/`, cases `CONF-OPS-NNN`, the same tests against each backend's image), e2e (Playwright against the end-to-end stack: in full on FastAPI, the reference backend; one smoke journey on each other backend).

| Requirement | Level(s) | Tests |
|---|---|---|
| BKO-R1 | unit, conformance, e2e | Route tables of both assemblies; the public address answers `404` to every path of the operator document; a request for the other host name is refused |
| BKO-R2 | conformance (security list) | An account's credentials, an invited operator, a suspended operator: the same answer as a wrong password |
| BKO-R3 | conformance (security list), e2e | No session before the factor; a public session cookie and a bearer token presented to the operator API; an operator cookie presented to the public API; Playwright: sign in with a generated code |
| BKO-R4 | integration, conformance | Changing own role, suspending self; the last `lead` suspended or demoted; two concurrent changes leave one `lead` |
| BKO-R5 | conformance | A suspended or demoted operator mid-session: the next request is refused |
| BKO-R6 | integration, conformance | Idle and absolute expiry (clock controlled in integration); a sensitive operation with an old proof answers `step_up_required` |
| BKO-R7 | conformance (security list) | Acceptance without the code, with an expired or used link or code; no route resets by email |
| BKO-R8 | conformance | The sixth wrong code refused; public failures do not consume the operator's quota |
| BKO-R10 | conformance (generic, from the document) | Every route with a role lacking its capability; a route with no declared capability fails the document check |
| BKO-R11 | conformance (generic), integration | A missing or short reason refused; the audit record present after each operation and absent after a failed one (rolled back) |
| BKO-R12 | integration, conformance | One event per hour and target; a search event without terms; the page fails when the event cannot be written |
| BKO-R13 | conformance (generic) | Every response of the document scanned for secret field names and value shapes |
| BKO-R14 | unit (architecture) | Operator routers and commands import services, never models or sessions; the required commands of `contract/commands.md` exist in each backend |
| BKO-R15 | conformance, e2e | Search and page contents; one Playwright journey from search to page |
| BKO-R16 | conformance, e2e | Each operation and its refusal by state; the emails found in Mailpit |
| BKO-R17 | conformance | Lists; appointing an owner only where none exists |
| BKO-R18 | integration, conformance | Retry and cancel semantics per status; only the five statuses `pending`, `running`, `succeeded`, `failed`, `canceled` appear, never an engine's word; a running job whose worker was killed shows `stalled: true` (integration, per backend) |
| BKO-R19 | integration | A partial report when a part does not answer |
| BKO-R20 | conformance, e2e | Invite, role change, suspend, reactivate, reset and their emails; all refused to `support` and `operations`; the 90-day flag |
| BKO-R21 | conformance, e2e | Maintenance on: public `503` with `Retry-After`; health, configuration and webhooks still served; backoffice reachable; the waiting screen |
| BKO-R22 | e2e | The stack without the backoffice process passes the existing journeys |
| BKO-R23 | e2e | The notice is shown at sign-in and present in the invitation email |
| BKO-R24 | unit (architecture), e2e | `backoffice/` imports only `packages/*`; the smoke journey (one operator sign-in) passes against each backend in the merge queue; the full journeys pass against each other backend nightly, for the modules it announces |
| BKO-R25 | unit, e2e | With a manifest lacking a module, no navigation entry, no route, no search result; an old contract version hides the module; conformance: the modules a backend's manifest lacks are exactly those of its gap file |
| BKO-R26 | unit, e2e | Navigation per role; a direct link shows "not allowed" |
| BKO-R27 | unit, conformance | The page offers exactly `available_operations`; `available_operations` matches the state for each operation; a `409` reloads |
| BKO-R28 | unit, e2e | Filters and ordering round-trip through the address; next and previous; a saved view reopens the same list |
| BKO-R29 | unit | The dialog sends reason, fields and `Idempotency-Key`; on `step_up_required` it asks the factor and retries once with the same key |
| BKO-R30 | unit, conformance | Typed confirmation blocks until it matches; `dry_run` changes nothing (state compared before and after) |
| BKO-R31 | unit, e2e | 101 rows refused; per-row results; stop halts; the batch identifier in the audit records |
| BKO-R32 | conformance | Row cap and its header; columns equal the allow-list; a cell starting with `=` is neutralized; capability, proof and reason required; the audit record |
| BKO-R33 | unit, conformance | Counts bounded; a failing part shown as unknown; links carry the right filters |
| BKO-R34 | conformance, e2e | Results limited by capability; an identifier opens its record; the palette by keyboard |
| BKO-R35 | conformance, e2e | Filters; removal recorded and shown in the organization's Activity as done by support |
| BKO-R36 | conformance | Filters; `audit.read_all` refused to other roles; labels from the registry; the date-range bound |
| BKO-R37 | conformance | States; no body and no address in lists; a single-use-link email cannot be sent again |
| BKO-R38 | integration, conformance | Replay keeps identity and duplicate protection |
| BKO-R39 | conformance | No content and no link in any response; the preview of orphan deletion |
| BKO-R40 | conformance, e2e | The announcement in `GET /api/config` between its start and end only; rendered as text; a link outside the allow-list refused; the deployment view matches the configuration |
| BKO-R41 | conformance | Export delivered to the account only; the operator's response holds no content or link; cancel refused once cleanup started; the limit cleared |
| BKO-R42 | conformance | Preview counts; a personal organization refused; owners' email |
| BKO-R43 | conformance, e2e | Enrollment and sign-in with Playwright's virtual authenticator in the three browsers; codes refused under `OPERATOR_FACTORS=passkey` |
| BKO-R44 | conformance | A request without `Sec-Fetch-Site: same-origin` refused, reads included; no CORS header on any answer; outside the network list `404`; the per-operator limits |
| BKO-R45 | unit, e2e | The band on every route and in the dialog; versions on the health page |
| BKO-R47 | e2e | axe on sign-in, a list, a detail page, the operation dialog, the dashboard; keyboard-only journey |
| BKO-R48 | unit | The catalog check of ADR-0076 on `backoffice/messages`; no hard-coded text (Biome rule) |
| BKO-R49 | unit | The request identifier in the error display; link templates rendered only when the value exists |
| BKO-R50 | e2e | An expired session returns to sign-in and back to the address; no automatic replay of an operation |
| BKO-R51 | unit (architecture) | dependency-cruiser: no feature imports another; `items` uses only the layer's public interface; the recipe's files exist for `items` |
| BKO-R52 | conformance | Own password and factor changes need a fresh proof; the last factor cannot be removed |
| BKO-R53 | integration | The operator attributes on the span (in-memory exporter); a marker placed in personal data appears in no span or log |

**Which backend the tests run against.** Unit and component tests need none (MSW answers typed by the generated client). On every pull request, for the backends the change touches: the backend's own tests, the comparison of the operator document and of the generated client, the schema comparison, and the conformance suite against that backend's image; declared gaps are skipped, an undeclared difference or an expired gap fails. In the merge queue: the backoffice's Playwright journeys in full against the FastAPI stack, the reference; one smoke journey (one operator sign-in, ending on the home page) against each other backend's stack when that backend exists. Nightly: the full Playwright journeys against each other backend, not blocking, reported. CI selection follows ADR-0102 and ADR-0123: a change under `backoffice/` or `packages/operator-api-client/` runs the backoffice's checks; a change in `contract/` (the operator document included) or in `conformance/` runs the backoffice's and every backend's.

## Glossary additions

Applied to `docs/glossary.md` when this spec is approved (ADR-0090): *backoffice* (the operators' web application; never "admin panel"); *operator* (redefined: a person with an operator identity, or running operations commands; never an account); *operator role* (`support`, `operations`, `lead`; distinct from an organization role); *capability* (an operator's permission, named `<module>.<verb>`); *operator API* (the HTTP surface under `/api/operator`); *module* (one area of the backoffice and of the operator API); *resource* (a kind of record with a list and a detail); *operation* (a named change run by an operator); *manifest* (what a backend announces of its modules and operations); *second factor*; *fresh proof* (a second-factor proof less than five minutes old); *access event* (the record of an operator reading personal data); *runtime setting* (an operational value changed while the product runs). The entry on feature flags is corrected: operational switches are runtime settings.

## Closing
