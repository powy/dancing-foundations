# Default Content

## How to use this document

This document lists what the project ships with by default: pages, flows, example code and legal pages. Technology choices are in the Architecture Decision Records ([index](adr/README.md)); references like ADR-0018 point there.

- **IDs** C01, C02… are permanent, like ADR numbers.
- **Statuses** follow the same scale: Proposed, To discuss, Accepted, Rejected.
- Everything here is a generic baseline, meant to be renamed, extended or removed as the product takes shape.

| ID | Content | Status |
| --- | --- | --- |
| C01 | Default pages | Accepted |
| C02 | Account and authentication flows | Accepted |
| C03 | Example CRUD entity | Accepted |
| C04 | Default account settings | Accepted |
| C05 | Legal notice (France) | Accepted |
| C06 | Privacy policy (GDPR) | Accepted |
| C07 | Cookies and consent | Accepted |
| C08 | Account deletion and data export | Accepted |
| C09 | Terms of use | Accepted |
| C10 | Operational basics | Accepted |
| C11 | Organization flows | Accepted |

## C01 — Default pages

The project ships with these pages, built with the default component layer (ADR-0042) and covered by end-to-end tests where marked.

| Page | Route | Access | E2E test |
| --- | --- | --- | --- |
| Sign in | `/sign-in` | Public | Yes |
| Sign up | `/signup` | Public | Yes |
| Complete sign-up (landing from the email link): choose a password, accept the terms | `/signup/complete#token=…` | Public, token in the URL fragment (ADR-0050) | Yes |
| Forgot password (request a link) | `/forgot-password` | Public | Yes |
| Reset password (landing from the email link) | `/reset-password#token=…` | Public, token in the URL fragment (ADR-0050) | Yes |
| Main page, with an account icon in the corner (profile, settings, sign out) | `/o/{organization_id}/`; `/` redirects to the default organization (ADR-0054) | Signed in | Yes |
| Profile (name, email and whether it receives email, sign out everywhere, export my data, delete my account; a link to change the password; C08) | `/account/profile` | Signed in | Yes |
| Sign-in methods (password and linked identity providers; C02, ADR-0070) | `/account/sign-in-methods` | Signed in | Yes |
| Settings (C04) | `/account/settings` | Signed in | Smoke |
| Example entity list, detail, create, edit (C03) | `/o/{organization_id}/items` | Signed in | Yes |
| Create an organization (C11) | `/o/new` | Signed in | Yes |
| Organization settings, general: rename, leave, delete (C11); not offered for the personal organization | `/o/{organization_id}/settings` | Member; changes per role (ADR-0045) | Yes |
| Organization settings: members, roles, invitations (C11) | `/o/{organization_id}/settings/members` | Member; changes per role (ADR-0045) | Yes |
| Organization settings: activity, the audit log of the organization (ADR-0077) | `/o/{organization_id}/settings/activity` | Permission audit.read, owners by default (ADR-0045) | Yes |
| Accept an invitation (landing from the email link) (C11) | `/invite#token=…` | Public, token in the URL fragment (ADR-0050); accepting requires sign-in | Yes |
| Legal notice, privacy policy, cookie policy, terms (C05–C09) | `/legal/*` | Public | Smoke |
| Not found and error pages | any | Public | Smoke |

The return from an external identity provider is not a page: it is an address of the API (the OIDC callback, ADR-0017), which then sends the browser to the main page or to the completion of sign-up.

The footer links to the legal pages on every page, signed in or not.

## C02 — Account and authentication flows

These flows are those of the local issuer (ADR-0017), with sessions from ADR-0018. An identity provider plugged in later adds sign-in methods next to the local one; sessions, organizations and these rules stay the same.

**Sign up**

No account exists before its email address is verified (ADR-0070, point 4).

1. The person submits their email address only. The answer is always the same, "We sent you a link", whether or not the address already has an account.
2. An email is sent to the address. If no account uses it, the email holds a single-use link that expires (24 hours by default). If an account already uses it, the email says so and offers to sign in or to reset the password. Until the link is used, nothing exists but a pending request: nobody can sign in with it, and asking again sends a new link, within the rate limits (ADR-0085).
3. The link opens a page (GET, no state change) where the person chooses a password and accepts the terms of use (C09, version and date recorded). This follows the rule that GET never changes state (ADR-0018) and prevents link scanners and email previews from consuming the token. The explicit action (POST) consumes the token and creates the account, with its personal organization, of which the new account is the owner, in the same transaction (ADR-0044, ADR-0072); the person never has to see that organization until they create or join another one. The person is then signed in.
4. Password strength is checked (at least 12 characters, not in a list of breached passwords). The length is configurable and no rule on symbols or digits is imposed. NIST SP 800-63B revision 4 requires 15 characters when the password is the only factor, as here, and 8 with a second factor; 12 was chosen as the compromise between that requirement and what people accept, and a project with higher stakes sets 15. The list of breached passwords is a file of the most common passwords shipped with the authentication package, so the check works with no network, in development, tests and production alike. An online check against a breach database (the k-anonymity range API of Have I Been Pwned, which never receives the password) is available behind an adapter with a short deadline (ADR-0065) and is off by default; a project turns it on by configuration, and sign-up then falls back to the shipped list if the service does not answer. Turning it on by default in production was the alternative: more protective, but production would call an external service by default, which the foundation does not do.
5. A pending request that is never used expires and is purged with the other expired tokens (ADR-0079). There is no unverified account, so no banner, no restricted mode and nothing else to clean up.

**Sign in and sign out**

1. Generic error message whether the email or the password is wrong.
2. Successful sign-in creates a session (ADR-0018) and rotates any previous session token.
3. Sign out deletes the current session; "sign out everywhere", a button of the Profile page, deletes all sessions of the account.

**Password reset**

1. The forgot-password form always answers the same message, whether the email exists or not, so accounts cannot be discovered.
2. If the account exists, an email with a single-use link is sent. The token is random, stored hashed, and expires after a short delay (for example 30 minutes).
3. Setting a new password consumes the token, invalidates all other reset tokens, and revokes all existing sessions.
4. A confirmation email informs the person that the password changed.

**Profile changes**

- Sensitive changes (email, sign-in methods, account deletion) and downloading the data export require a recent re-authentication by the method the account has: its password, or a new sign-in at its identity provider, or a code sent to its email address when it has no password (ADR-0070). Changing the password is done on the Sign-in methods page only, which Profile links to; it requires the current password when one exists, and revokes other sessions.
- Changing the email requires a recent re-authentication, sends a verification link to the new address, and a notice to the old one; the change applies only after verification.
- **Sign-in methods** (its own page, C01): list the password and linked identity providers; link a provider after re-authentication; remove one, except the last usable method; an account without a password can add one through a link sent to its account email (ADR-0070).
- **Undeliverable address.** When the email provider reports that the account's address bounced, was reported as spam or is suppressed (ADR-0041, ADR-0066), the Profile page says that emails to this address are not being delivered, and offers to change it or to check it again by a confirmation link. The message is a translated sentence (ADR-0076). Nothing else is blocked: sign-in works as before.
- **Signing in with a provider whose email matches an existing, unlinked account** never merges the accounts: the page asks the person to sign in with their usual method and link the provider from the Sign-in methods page (ADR-0070).

**Protections common to all flows**

- Rate limiting per IP and per account on sign in, sign up (each request sends a link), forgot password, and re-authentication by password or by an emailed code; per account and per new address on an email change request (ADR-0085).
- All tokens (session, reset, verification) are random, stored hashed, single-use where applicable, and time-limited.
- Security-relevant events (sign-in, failed sign-in, password change, email change, session revocation) are recorded in the authentication audit log (`auth_events`, ADR-0017), without secrets.
- Web clients use the session cookie. Mobile apps and command-line tools use the same sessions through a bearer token, off by default (`APP_BEARER_SESSIONS_ENABLED`, ADR-0107): a sign-in of its own returns the token, and every route that needs a session accepts it in the `Authorization` header. Such a session lasts one year at most and ends after 90 days without use (90 and 14 days for the cookie); an email change confirmed with its token ends the account's other sessions.
- Every flow above is covered by the authentication package's security test suite (ADR-0046).
- Every link sent by email (verification, password reset, email change) opens a page; only an explicit action on that page consumes the token.

## C03 — Example CRUD entity

A placeholder entity, `items`, shows the complete pattern once so every new entity is a copy of it. It is meant to be renamed or duplicated for real entities.

| Field | Type | Notes |
| --- | --- | --- |
| `id` | UUID | Primary key |
| `organization_id` | UUID | References `organizations.id`; every query is scoped by organization (ADR-0044) |
| `created_by` | UUID | References `accounts.id`; who created the item, not who owns it |
| `title` | text, 1–200 characters | Required |
| `description` | text | Optional |
| `created_at`, `updated_at` | timestamp with time zone | Set by the database |
| `version` | integer | Incremented by every update; carried by `ETag` and returned as a read-only field (ADR-0067) |

What it demonstrates:

- **Full vertical slice** in one feature folder (ADR-0003): model, migration, Pydantic schemas, service, router, frontend pages, generated client query options.
- **Ownership and permissions:** items belong to an organization. An account sees the items of the organizations they are a member of; what they may do is decided by the permission function (`can`, ADR-0045) according to their role. An item of another organization returns 404, not 403, so its existence is not revealed.
- **Pagination and sorting** on the list endpoint, so the pattern scales beyond a demo: cursor pagination, three declared orderings with their indexes (ADR-0060, ADR-0061).
- **Tests at every level:** service unit tests, API integration tests on a real database (ADR-0031), frontend component tests (ADR-0033), one end-to-end journey (ADR-0034).
- **Attachments:** files attached to an item (upload, list, download, delete), the reference for every file feature: storage interface, upload policies, safe serving, and consistency between database and storage (ADR-0055–ADR-0059).

A generic data table (a type column plus a JSON payload) is deliberately avoided: it bypasses constraints, indexes and validation.

## C04 — Default account settings

Stored as described in ADR-0016. Defaults apply until the person changes them.

| Setting | Values | Default |
| --- | --- | --- |
| Theme | light, dark, system | system |
| Language | from the enabled locales (ADR-0076) | browser language if enabled, else English. The server never sees the browser's language, so the interface sends its current language at sign-up, where it is recorded (ADR-0072, sign-up data); emails use the recorded language (ADR-0076) |
| Time zone | IANA time zone | browser time zone |
| Product email notifications | on, off | off |

Security emails (password changed, email changed) are always sent and are not a setting.

## Legal and privacy (France, GDPR)

These pages ship as templates with placeholders, to be filled in. They reflect common French and EU requirements as understood today and are not legal advice; a project handling sensitive data or payments should have them reviewed.

### C05 — Legal notice (mentions légales)

Mandatory for any website published from France, under the LCEN. The template has fields for:

- **Publisher:** for a company, name, legal form, share capital, registered office, SIREN/RCS number, VAT number; for an individual professional, name and address; in both cases a contact email or phone.
- **Publication director:** the person legally responsible for the content.
- **Host:** name, address and phone number of the hosting provider (ADR-0040).

### C06 — Privacy policy (GDPR)

Required as soon as personal data is collected, which an account system always does. The template covers the information GDPR requires when data is collected:

- Identity and contact of the data controller (and DPO if any).
- Each purpose of processing with its legal basis (account management: contract; security logs: legitimate interest; optional newsletters: consent).
- Data categories, recipients and processors (host ADR-0040, email provider ADR-0041, identity provider if a project plugs one in (ADR-0017)), and any transfer outside the EU with its safeguard.
- Retention period per data category (inactive accounts deleted after 2 years and a warning, C08; security logs kept for a limited time; the raw delivery events of the email provider, which can hold an address, 30 days, ADR-0066).
- Rights of the people concerned (access, rectification, erasure, portability, objection, restriction) and how to exercise them, plus the right to complain to the CNIL.

Alongside the public policy, each project keeps an internal record of processing activities; a template is included in `docs/`.

### C07 — Cookies and consent

- **Default state: no consent banner.** By default, the project only sets strictly necessary cookies (the session cookie of ADR-0018, and a CSRF token if used). These are exempt from consent under the CNIL's interpretation of the ePrivacy rules, so a cookie policy page listing them is enough.
- **When a banner becomes mandatory.** As soon as a project adds non-essential cookies or trackers (most analytics, advertising, embedded third-party content). Consent must then be collected before any such cookie is set, refusing must be as easy as accepting, and the choice is remembered for a limited time, after which the person is asked again.
- **Analytics without a banner.** Some audience measurement tools, configured as the CNIL requires (strict purpose, anonymized data, limited retention), can run without consent; this is decided per project.
- The project includes a cookie policy page and a consent component kept disabled until a non-essential cookie is introduced.

### C08 — Account deletion and data export

GDPR gives people the right to erasure and to data portability; offering both in the UI avoids handling requests by hand.

- **Delete account** (profile page): requires re-authentication (ADR-0070). The account is first set to "being deleted", which blocks all access (sessions revoked, sign-in refused) in the same transaction that enqueues the cleanup; organizations and files are then cleaned up by idempotent, resumable tasks, and the authentication data (sign-in methods, sessions, tokens, factors) is deleted last (ADR-0072). A confirmation email is sent once done; its outbox row stored the address when the deletion was requested, before the anonymization (ADR-0041). The personal organization is deleted with its data, as are organizations where the account is the only member. If the account is the last owner of an organization that has other members, deletion is blocked until another member is made owner (C11). The `accounts` row itself is kept but anonymized by the package: email replaced by a unique non-routable value, `deleted_at` set. The application deletes the profile row (name, avatar). References such as `created_by` therefore stay valid; the API states that the account is deleted, and the interface shows "Deleted account" in the reader's language, a translated text that is not stored (ADR-0072, ADR-0076). Audit log entries are kept and point to the anonymized row; they remain pseudonymized personal data until their retention period ends (ADR-0077). A short grace period with cancellation is optional per project.
- **Inactive accounts are deleted.** An account with no sign-in and no use for 2 years receives a warning email; 30 days later, still unused, it is deleted exactly as if the person had asked. Signing in cancels it. An account that is the only owner of an organization with other members is never deleted this way. The package records the date of the last activity, at sign-in and at most once a day afterwards. Both delays are in the retention registry (ADR-0079), so a project changes them. Two years after the last action is the CNIL's recommendation for customer accounts, not a legal limit; the 30 days are this project's choice. Keeping accounts until their owner deletes them was the alternative: nothing to build, but each project would have to solve it before launch.
- **Export my data:** a ZIP archive, generated on request and offered for download. Data of shared organizations belongs to the organization and is exported by its owners.
  - **Content.** `data.json` holds the profile, settings, memberships, terms acceptances (C09) and the data of the organizations the account is the only member of. A `files/` folder holds the files of those organizations, each named by its identifier and display name and referenced from `data.json`. Uploaded files are data the person provided, which portability covers; a JSON file alone could not carry them. JSON with download links was rejected: the links expire or need a session, so the export would not stand on its own.
  - **Generation.** A task (ADR-0052) streams the archive into storage without holding it in memory, as an account file with the purpose `export` (ADR-0055). It checks for abort requests between files (ADR-0080) and is recorded in the audit log (`export.requested`, `export.completed`, ADR-0077). A size limit, set per project, makes an oversized export fail with a clear message instead of running for hours.
  - **Download.** Through the account routes only, as a download, after a recent re-authentication (ADR-0070). Refused after 7 days, even if the purge is late (ADR-0079).
- Logs and backups: the privacy policy states how long they keep traces of deleted accounts; logs avoid storing more personal data than needed.

### C09 — Terms of use

**Why a template ships by default.** In France, terms of use (CGU) are not mandatory as such but strongly recommended for a service with accounts; to be enforceable they must be visible and accepted. Separately, the EU Digital Services Act (Article 14) requires every provider of intermediary services, hosting included, to state in its terms any restrictions on use, its content moderation policy, how complaints are handled and how the terms change, in clear language. The foundation stores content provided by people (items, attachments), so terms are needed in practice as soon as a project opens to the public. Terms of sale (CGV) are a different document, mandatory when selling to consumers; they are added by the project that sells.

**What ships.**

- **A template page** `/legal/terms` with sections: purpose, access and account, acceptable use, content posted by people and moderation, complaints, liability, suspension and closure of accounts, changes to the terms, applicable law and disputes. The sections required by Article 14 of the DSA are marked as such.
- **Tracked acceptance.** A checkbox at sign-up (C02); the accepted **version** and the **date** are recorded per account. When the terms change version, every session is closed, and each person is asked to accept the new version at their next sign-in. Keeping sessions open and asking on the next page was the alternative: gentler, but it needs a state where a signed-in account can do almost nothing, on every route. An account that has signed in and not yet accepted can only accept, sign out, export their data or delete their account. The acceptance history is part of the data export (C08).
- **A warning** in the template: it must be reviewed by a lawyer before a public launch.

**No legal entity in the foundation.** The foundation has no publisher: it names no person, company, host or contact. All legal pages (C05 to C09) read the same publisher fields from one configuration (publisher name and legal form, registration numbers, address, contact, publication director, host), so a project fills them once. The values shipped are explicit placeholders (for example `TO FILL: publisher name`), never a plausible fake entity. Running in production mode with a placeholder still present fails at start-up, so a project cannot go live with unfilled legal pages; development and the seeded demo show the placeholders as they are.

This is general information, not legal advice.

## C10 — Operational basics

Small pieces every project needs in production, cheap to include from the start.

- **Health endpoints:** `/healthz` (process is up, no external check) and `/readyz` (database reachable within a short timeout, process not shutting down), used by the host and by end-to-end test start-up (ADR-0080).
- **Structured logs** in JSON with a request ID propagated from the frontend through the API, so one action of a person can be traced across logs. The identifier received is accepted only in a strict format and length (ADR-0050).
- **Error handling:** one error format for every error the API produces: RFC 9457 problem details with public codes (ADR-0083); friendly not-found and error pages in the frontend.
- **Security headers** on every response (content security policy, HSTS, no MIME sniffing, frame protection, `Referrer-Policy`). The frontend and the API share one origin (ADR-0018), so no cross-origin access is opened.
- **Seed data:** a command that creates a demo account with its personal organization and a few items, for local development and for a public demo environment.

## C11 — Organization flows

Organizations, memberships and roles are defined in ADR-0044 and ADR-0045; how a request targets an organization is ADR-0054. This section lists the flows shipped by default.

**Personal organization.** Every account has exactly one personal organization, created at sign-up. It is never shared: it cannot be left, transferred or deleted while the account exists, and nobody can be invited into it. To work with others, a person creates a new organization. This rule keeps account deletion, data export and the entry redirect free of special cases, and guarantees that every account always has at least one organization.

*Planned evolution, not in the baseline:* converting the personal organization into a team organization. The organization keeps its data, receives a real name and loses its personal flag; the account stays its owner and a new, empty personal organization is created. Account files (ADR-0055) are reassigned to the new personal organization in the same transaction, so they never sit in an organization others can join. No data moves, and the rule above still holds. It is added when a project needs it. Moving data between organizations is not offered: with composite foreign keys (ADR-0044) it means moving a whole graph of rows, specific to each data type.

**Creating an organization.** Any account can create one (every account has a verified email, C02); a name is required. The creator becomes its owner. The number of team organizations one account belongs to, created or joined, is limited by a setting (20 by default), so an account cannot fill the database; the personal organization does not count. Creating an organization, inviting and sending an invitation again accept an `Idempotency-Key` (ADR-0068), so a request sent twice by a dropped connection creates once.

**Roles.** Owner, admin, member (ADR-0044).

- Several owners are allowed, so an organization never depends on one person. Transferring ownership is therefore not a separate flow: an owner promotes another member to owner, then demotes themselves or leaves.
- An organization always keeps at least one owner. The last owner cannot leave, be demoted or delete their account while other members remain; another owner must be named first. The rule holds under simultaneous requests: each such operation locks the organization's row before checking (ADR-0069, rule 3).
- An owner can demote or remove another owner; the action is recorded.
- An admin manages members, admins and invitations, but not owners.
- Nobody can grant a role higher than their own.

**Invitations.**

1. An owner or an admin invites an email address with a role.
2. The invitation email holds a single-use link with a random token, stored hashed, that expires (for example after 7 days).
3. Opening `/invite#token=…` only shows the invitation: the page reads the token from the fragment and sends it in the body of a request, never in an address (ADR-0050). Accepting is an explicit action (a POST), as for the links of C02.
4. Only a signed-in account whose email matches the invited address can accept; an account's email is always verified (C02). A forwarded or intercepted link grants nothing. An account signed in with another address is told which address the invitation is for. A person without an account signs up with that address, then accepts.
5. An existing account is never added without accepting.
6. Owners and admins can list, resend and revoke pending invitations. Sending is rate-limited (ADR-0085).
7. An invitation is valid only while its sender still has the right to invite in that organization; this is checked when it is accepted (ADR-0047). A sender who is removed or demoted cannot leave a way in behind them. Nor can an account that is blocked or being deleted: the invitations it sent are revoked, none can be read or accepted while the account is not active, and unblocking brings none back. The cost is accepted: after an ordinary departure, the pending invitations of that person are sent again by someone else. Keeping them valid until revoked or expired was the alternative.

*Optional per project, disabled by default:* a reusable invitation link (anyone with the link can join). It has an expiry date, can be disabled, and is capped at the member role.

**Renaming an organization.** Owners and admins, on the general page of the organization's settings; recorded in the audit log.

**Leaving and removing members.**

- A member can leave; an owner or admin can remove a member, within the role rules above. Access ends at the next request, since membership is re-checked on every request (ADR-0044, ADR-0054).
- Data created by a member stays in the organization: it belongs to the organization, not to its author.
- The last member leaving deletes the organization, after confirmation.

**Deleting an organization.** Owners only, with re-authentication and the organization name typed to confirm. All its data is deleted. A grace period with cancellation is optional per project, as for accounts (C08). Members whose default organization it was are sent to their personal organization by the entry redirect (ADR-0054).

**Deleted accounts.** Rows created by a deleted account keep their `created_by`, which points to the anonymized `accounts` row (C08) and is shown as "Deleted account".

**Interface.**

- The organization selector stays hidden while the account's only membership is its personal organization (ADR-0054).
- Pages: create an organization; organization settings with a general page (rename, leave, delete), members, roles and pending invitations, activity (ADR-0077), and invitation landing (C01).

**Tests.** End-to-end journey: invite an address, read the email in Mailpit, sign up with that address, accept, see the organization's items. Integration tests cover the role rules, the last-owner rule, refusal of an invitation accepted from another address, and loss of access after removal.

**Audit.** Membership changes (invitations, role changes, removals, departures) are recorded in the business audit log and shown to owners on the Activity page (ADR-0077).
