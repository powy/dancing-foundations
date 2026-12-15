# ADR-0117: Operator permissions and audit: capabilities per operator role in code, safeguards on dangerous operations, reads of personal data recorded

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Operations
- **Priority:** P2 for roles in code against roles in the database (everything goes through `can()`, so it can change later); P1 for the trace of reads and the safeguards, which every operation of three backends carries
- **Related:** spec decisions BKO-D5, BKO-D20, BKO-D21; open question BKO-Q7. When accepted, it changes ADR-0045 (`can()` takes an actor, an account or an operator), ADR-0077 (a family of access events that carry no reason) and ADR-0018 (a second kind of read that writes); their status lines then say so

**What is decided.** What an operator may do, how it is checked, what stands in front of a dangerous operation, and what is recorded. ADR-0074 gives the frame: services receive an explicit actor, and an operator context holds "an explicit list" of capabilities.

## Permissions

| Option | Pros | Cons |
| --- | --- | --- |
| **Named capabilities, grouped into a few operator roles in code, checked by `can()` with the operator as the actor (chosen)** | One function, tested as a table of cases (ADR-0045); a role is a list in code, reviewed like code and identical in the three backends because it is part of the contract; the command line and the backoffice share it; the most sensitive configuration cannot be edited from the interface it protects | A new operation needs its capability and its place in a role; changing a role is a release |
| One level: every operator can do everything | Nothing to design | A person hired to answer support requests can delete accounts and invite operators: no least privilege, the first recommendation of the Twitter investigation |
| Roles and capabilities edited in the backoffice, stored in the database | A project adjusts without a release; a large team makes its own roles | Tables, screens, a cache and audit for a matrix that changes a few times a year; a compromised `lead` session can widen every role; three backends to keep equal |
| A policy engine (Casbin, Oso, OPA) | Expressive rules | A dependency and a language for a list of some thirty names (ADR-0045 already set this aside) |

**Justification.** Operators are few and their jobs are few: a list in code is enough, visible in review and out of reach of the interface. Stored roles can replace it later without touching a caller, since everything goes through `can()`. The interface shows the matrix read-only (who can do what), so the list is not hidden in code from the people it governs.

**Capabilities.** A capability is named `<module>.<verb>` and groups the operations that the same people may run: `accounts.read`, `accounts.support` (the operations of the `support` role), `accounts.manage` (those of `operations`), `jobs.manage`, `operators.manage`, `<module>.export`. Some thirty names for the foundation's modules; the full list is in the spec's contract table. An operation keeps its own name (`accounts.block`) and its own audit code; several operations may share a capability. Each operator route declares exactly one capability. Sensitive capabilities, which need a fresh second-factor proof (ADR-0116), are marked *. A project adds its own with its modules.

**The operator roles** (a starting list; a project renames, splits or adds).

| Role | Meant for | Capabilities |
| --- | --- | --- |
| `support` | Answering people | Read: accounts, organizations, items, emails, files (metadata), jobs, webhooks, health, runtime settings, the activity of a record. Operations: send again a pending sign-up or email-change email; send a password reset email; revoke an account's sessions; clear an account's sign-in limit; start an account's data export, delivered to the account |
| `operations` | Running the product | Everything above; block* and unblock an account; start* and cancel an account deletion; appoint an owner to an organization that has none*; start an organization's deletion*; remove an item*; retry and cancel jobs; send a failed email again; replay a webhook; run the storage reconciliation; delete orphan stored objects*; change runtime settings*; export lists as CSV* |
| `lead` | Deciding who is an operator | Everything above; read operators; invite*, change the role of*, suspend* and reactivate* operators; reset an operator's access*; read the whole audit log, access events included |

These are operator roles, a different thing from the organization roles owner, admin and member (ADR-0044), and none reuses one of those names. A read-only `auditor` role (every read, no operation) is the first one a project is likely to add; it is not in the starting list because one more role is one more thing to explain to a team of two. Starting an account's data export is a `support` capability because the export is delivered to the account itself; keeping it out of `support` was considered (BKO-Q7).

**Rules.**

1. **One function, two kinds of actor.** `can(actor, action, resource)`: the actor is an account (with its membership, as today) or an operator (with its role). Services receive the actor as an argument; nothing reads a global. List endpoints use a query scope built from the same rules (ADR-0045): for an operator the scope is not limited to one organization.
2. **Deny by default.** An operator route with no declared capability fails a test, and the capability is written in the OpenAPI document (`x-operator-capability`, ADR-0190), so the test is black-box and runs on every backend: the conformance suite (ADR-0124; TypeScript in `conformance/`, cases `CONF-OPS-NNN`) calls every route of `contract/openapi-operator.json` with a role that lacks it and expects `403` with the code `capability_required`. The backoffice hides what an operator cannot do (ADR-0191); that is comfort, never the check.
3. **The operator context** carries the operator's identifier, role, session and how the identity was established: a *backoffice session*, or *declared* on the command line (ADR-0074). A declared operator has no row and no role: the command line's access is controlled by the host, it holds every capability, and its audit records carry the declared name.
4. **Every change is recorded** in `audit_events` under `ops.*` codes, in the transaction of the change (ADR-0077), with the operator, the target and the mandatory reason. The actor of an operator event is the operator's own identifier, never an account's (ADR-0116). The command line and the backoffice write the same codes. The codes and their allowed detail fields are the same in every backend: they are listed in `contract/stored-formats.md`. A refused attempt changes nothing and is written to the application's log with the operator and the capability (ADR-0077; ASVS 16.3.2 asks that failed authorizations are logged).
5. **Operators see what was designed to be seen.** No capability shows a password hash, a token, a second-factor secret, the content of a stored file, of an email or of an export, or the payload of a job or a webhook.
6. **Who reads the audit log.** `support` and `operations` see, on a record's page, its business activity and the operator events that target it. `lead` sees every event, including access events and their own. Nobody can edit or delete one (ADR-0081). The route behind it, `GET /api/operator/audit-events`, is also how the conformance suite reads audit events (one of the two helpers that suite needs from every backend), so every backend that offers the backoffice has it (ADR-0124).
7. **Retention** of operator events is the 12 months of ADR-0077, inside the six months to one year the French regulator recommends for such logs. Operators are told, in their invitation and at each sign-in, that their access is recorded.

## Safeguards on dangerous operations

An operation declares which safeguards apply to it (ADR-0190); the interface's one operation dialog applies them all (ADR-0115).

| Safeguard | Applies to | Built |
| --- | --- | --- |
| A reason, 10 to 500 characters, stored with the audit record | Every operation | Yes |
| The target and the environment shown before confirming | Every operation | Yes |
| A fresh second-factor proof, less than five minutes old | Operations marked sensitive | Yes |
| A typed confirmation (the target's identifier or name) | Operations that cannot be undone (deletions) | Yes |
| A preview that changes nothing and shows what would happen (counts) | Operations with wide effect: an organization's deletion, deleting orphan objects | Yes |
| A bound on bulk runs: 100 targets at most, only operations declared safe to repeat | Bulk operations | Yes |
| A notice to the person concerned | Blocking an account, starting its deletion, starting its export (to the account); invitation, role change, suspension and reset (to the operator) | Yes |
| Approval by a second operator | Operations a project lists | Designed, not built |

**Approval by a second operator (four-eyes).**

| Option | Pros | Cons |
| --- | --- | --- |
| **Designed, with its place in the contract; built by the project that has the team for it (chosen)** | A product with one or two operators is not blocked; the contract already says where it goes, so adding it changes no existing operation | Not available on the first day |
| Built in the scaffold, off by default | Ready when needed | A table, a waiting state, expiry, notifications and screens in three backends, exercised by nobody until a team reaches four or five operators |
| Never | Nothing to design | NIST SP 800-53 (AC-3(2), dual authorization), ASVS 2.3.5 (level 3) and the Twitter investigation all recommend it for high-risk functions |

The design, so a project builds it the same way: a setting lists the operations that need approval. Calling one creates an approval request (operation, target, input, reason, requester, expiry of 24 hours) and answers `202` with the code `approval_required`. Another operator holding the same capability approves it after a fresh proof; the operation then runs with the requester as the actor and the approver recorded beside. Nobody approves their own request. The requests are a resource like any other (list, detail, two operations: approve, reject).

## Tracing reads of personal data

| Option | Pros | Cons |
| --- | --- | --- |
| **Access events in `audit_events`, a code family of their own (`access.*`), with no reason asked (chosen)** | "Who looked at this account" is answered by the same log, with the same privileges, retention and screen as every other trace; no new table | ADR-0077 requires a reason for operator codes: this family is the stated exception; more rows in the audit table |
| A separate access-log table | The audit table keeps only changes | A second table with the same privileges, purge and view to build, for the same kind of fact, in three backends |
| The application's logs only | Nothing to build | Not queryable by account from the backoffice; kept by the telemetry backend, whose retention and access are not the application's |
| Ask a reason before each view | Every access is justified | Support stops reading or types the same word each time: the reason becomes noise |

- **What is recorded.** Opening the page of an account, of an organization's members, or of any record a module marks as personal data: the operator and the target's identifier, never the data seen. A search or a filtered list of such records is recorded as a search, with the number of results and without its terms, since a term can be an email address. A CSV export is an operation: it has a reason, and its record keeps the resource, the filters' names and the number of rows.
- **Once per hour.** One access event per operator, target and hour: an interface that fetches again on focus does not write a row each time.
- **In the request's transaction.** If the event cannot be written, the page is not served. A read that writes a row is a stated exception to "GET never changes state" (ADR-0018). So that no other site can make an operator's browser record accesses in the operator's name, the operator API refuses every request that does not come from its own pages, reads included (ADR-0114, rule 5).
- **An index by target** on `audit_events` is added with the first screen that reads by target; ADR-0077's index is by organization and date.
- Lists of non-personal data (jobs, health, settings) are not recorded.

## Discussion

- **Alerting on unusual access** (one operator opening hundreds of accounts) is analysis over these events. The scaffold gives the data and a filter by operator in the audit explorer; the alert belongs to the project's monitoring.
- **Recertification.** The operators list shows each operator's role and last sign-in, so a `lead` can review access regularly, as the Twitter investigation recommends; an operator who has not signed in for 90 days is flagged on that list. Nothing is suspended automatically.

**Depends on:** ADR-0018, ADR-0044, ADR-0045, ADR-0054, ADR-0074, ADR-0077, ADR-0079, ADR-0081, ADR-0083, ADR-0114, ADR-0116, ADR-0119, ADR-0124, ADR-0190, ADR-0191.

## Sources

Checked on 2026-12-14.

- [OWASP ASVS 5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/en): 8.4.2 (administrative interfaces), 16.2.1, 16.3.1 and 16.3.2 (what is logged; at level 3, access to sensitive data), 2.3.5 (multi-user approval, level 3), 7.5.3 (further authentication before highly sensitive operations)
- [NIST SP 800-53 r5, AC-3(2) dual authorization](https://csf.tools/reference/nist-sp-800-53/r5/ac/ac-3/ac-3-2/) (read on a mirror, not on nist.gov)
- [AWS Multi-party approval](https://docs.aws.amazon.com/mpa/latest/userguide/what-is.html) (an example of the pattern in a product)
- [NYDFS, Twitter Investigation Report](https://www.dfs.ny.gov/system/files/documents/2026/07/Twitter-Investigation-Report.pdf) (least privilege with regular recertification, approval by a second employee for high-risk functions, logging with monitoring)
- [CNIL, recommendation on logging](https://www.cnil.fr/fr/la-cnil-publie-une-recommandation-relative-aux-mesures-de-journalisation) (18 November 2021; six months to one year; the full text and its exceptions were not read)
- [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)
