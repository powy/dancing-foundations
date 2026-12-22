# ADR-0077: Business audit log

- **Status:** Accepted
- **Date:** 2026-12-05 (converted from the earlier register; its history is in the [changelog](changelog.md))
- **Topic:** Operations

*Reviewed by a second opinion and a final assessment, whose corrections are included: guarantees stated precisely, no foreign keys to rows that can be deleted, allowed fields per action, pseudonymized rather than anonymous data, the operations log of ADR-0074 merged in.*

**Why it matters.** Customers and support ask who did what in an organization: who invited this person, who made them an admin, who exported the data, who deleted the organization. Application logs (ADR-0050) cannot answer this reliably, and the history cannot be rebuilt after the fact. `auth_events` (ADR-0072) covers sign-ins and credentials only.

| Option | Pros | Cons |
| --- | --- | --- |
| **A dedicated table written by the application (chosen)** | Queryable ("everything Bob did in Acme"); retention under control; written in the same transaction as the action | Each audited action must be declared |
| Application logs (ADR-0050) | Already there | Hard to query; retention set by the log platform (ADR-0051); can be sampled or lost |
| Automatic row history (triggers, history tables) | Captures everything without effort | Records row changes, not intentions: shows that a `memberships` row changed, not that "Alice made Bob an admin"; noisy; the database does not know the actor |
| External audit service or event-sourced design | Very complete | Out of proportion for a foundation |

**1. One table, `audit_events`.** Owned by the application, distinct from `auth_events` (owned by the authentication package, ADR-0072) but with the same column conventions, so both can be read together. It also stores the operations log of ADR-0074 under `ops.*` codes, so an action never has two competing traces.

| Column | Content |
| --- | --- |
| `id` | Primary key |
| `occurred_at` | The instant, UTC (ADR-0063) |
| `actor_type`, `actor_id` | `account`, `operator` (ADR-0074) or `system` |
| `organization_id` | The organization concerned; empty for an account-level action |
| `action` | A stable code, such as `membership.role_changed` |
| `target_type`, `target_id` | What the action applies to |
| `operation_id` | Links the events of one operation, such as a request and its completion |
| `details` | Only the fields the action code allows (point 5) |
| `request_id`, `trace_id` | Link to the request and its traces (ADR-0050) |

An index on `(organization_id, occurred_at, id)` gives stable cursor pagination (ADR-0060).

**2. The log outlives what it describes.** No foreign key on `organization_id`, `actor_id` or `target_id`, and no cascade, so `organization.deleted` survives the deletion of the organization. Readers, including the Activity page, accept an actor or a target that no longer exists ("deleted organization", "deleted account").

**3. The actor is the person responsible.** A task started by Alice records Alice as the actor: the task receives the actor in its arguments (ADR-0052). `system` is reserved for what nobody started, such as the scheduled purge. An operator is recorded as such, with how their identity was established (ADR-0074). There are no separate initiator and executor columns, since acting on behalf of an account is not provided (ADR-0074); a project that adds it adds an "on behalf of" field.

**4. When an event is written.**

- A database change and its event are written by the business service in the same transaction, without a commit of their own: if writing the event fails, the change fails too.
- Work that leaves the database or runs later records two events linked by `operation_id`: `*.requested`, then `*.completed` or `*.failed`. Examples: `export.requested` and `export.completed`, `account.deletion_requested` and `account.deletion_completed`.
- The log holds actions that happened. A refused or failed attempt made within the request is rolled back together with its event (`*.failed` is only for work that ran later and gave up for good); refusals go to application logs (ADR-0050), failed sign-ins to `auth_events`.
- The transaction does not protect against forgetting the event. Integration tests on each sensitive action check that the event is present and that it is rolled back with the action.

**5. An action registry in the code.** Each action code declares:

- the `details` fields it allows, validated like any input (ADR-0047);
- whether customers can see it;
- its label, translated (ADR-0076).

No raw payload, no model diff, no free text by default. Personal data is referenced by identifier, never copied: `membership.invited` targets the invitation, not the email address, and actor names are resolved when displayed, not stored. Operations codes require a `reason` (ADR-0074).

| Area | Default codes | Visible to customers |
| --- | --- | --- |
| Memberships (C11) | `membership.invited`, `membership.invitation_resent`, `membership.invitation_revoked`, `membership.invitation_accepted`, `membership.role_changed`, `membership.removed`, `membership.left` | Yes |
| Organizations | `organization.created`, `organization.renamed`, `organization.deleted` | Creation yes; deletion for operators only, the organization no longer exists |
| Data exports (C08) | `export.requested`, `export.completed`, `export.failed` | Yes |
| Accounts (C08, ADR-0072) | `account.deletion_requested`, `account.deletion_completed`, `account.deletion_failed` | No: an account spans several organizations |
| Operations (ADR-0074) | `ops.*` | No |

A feature that adds a sensitive action adds its code in the same change.

**6. Append-only through database privileges.**

- The application connects with a role that has `INSERT` and `SELECT` on `audit_events`, without `UPDATE`, `DELETE` or `TRUNCATE`. This role is not the owner role that owns the table and runs the migrations (ADR-0081), and cannot assume either: in PostgreSQL, the right to modify or drop a table belongs to its owner.
- Expired entries are removed only by the purge, through a database function that deletes nothing younger than the retention period. The roles, the function and the rules for a log table are decided in ADR-0081.
- A CI test checks that the application role fails to update, delete, truncate or drop the table, and that no foreign key can delete or modify its lines (ADR-0081).
- What this guarantees: protection against accidental deletion by a bug or an agent using the application's credentials. It is not proof of integrity against an administrator or a compromised application able to insert false events. No cryptographic chaining in the foundation.

**7. Personal data and retention.**

- Entries are pseudonymized, not anonymous. After an account is deleted, its events point to the anonymized `accounts` row (C08), but the identifier, organizations, dates and actions can still allow re-identification. The CNIL states that pseudonymized data remains personal data, so the log is treated as personal data.
- Retention defaults to 12 months. A project changes it by a migration that replaces the purge function, not by configuration (ADR-0081). It is justified by the log's purpose (security, and accountability toward organization owners), applied by the purge, and stated in the privacy policy (C06).
- A project with sensitive data can shorten it, or add a controlled function that clears the actor of deleted accounts (ADR-0081).
- The duration is a legal choice to review with the privacy policy, not a technical one.

**8. The Activity page (Default Content, C11).** A minimal page in the organization settings:

- a paginated list showing date, actor, action and target;
- a permission, `audit.read`, given to owners by default (ADR-0045);
- the organization filter imposed on the server through `OrganizationContext` (ADR-0054);
- only codes marked as visible, with their labels and allowed details, never the raw row or its JSON.

Selecting which events and fields are shown is part of access control.

**Not in the foundation.** Tracking downloads of exported files; cryptographic integrity; advanced search, export of the log and investigation tools, left to projects.

**Depends on:** ADR-0009, ADR-0045, ADR-0047, ADR-0050, ADR-0052, ADR-0054, ADR-0060, ADR-0063, ADR-0072, ADR-0074, ADR-0076, C06, C08, C11.

## Sources

- [CNIL, anonymization of personal data](https://www.cnil.fr/fr/technologies/lanonymisation-de-donnees-personnelles)
- [PostgreSQL, privileges](https://www.postgresql.org/docs/current/ddl-priv.html)
