# Glossary

One concept, one name, everywhere: in code, database, API, interface, specs, tests and conversations (ADR-0090; `docs/conventions.md`, rule 3). When a new domain concept appears, add it here first, in the same pull request as its code. Everything is written in US English (ADR-0090).

## People and access

| Term | Meaning | Code name | Not to be confused with / don't use |
|---|---|---|---|
| Account | A person's registration in the application: what signs in, and what holds a profile, settings, sessions and memberships. Owned by the authentication package (ADR-0072) | `Account`, `accounts`, `account_id` | Don't use "user" (ambiguous: the person, the record or a member), "customer", "login". Not a linked sign-in provider: that is a sign-in method (Auth.js and Better Auth call it an "account") |
| Person | The human in front of the screen. Not a domain object: a word for prose only | none | Don't use "user" |
| Account email | The account's own address, used for sign-in, recovery and security messages; separate from what a provider announces (ADR-0070, ADR-0072) | `accounts.email` | "Contact email" |
| Sign-in method | One way a given account can sign in: the local password, or a provider's issuer and subject (ADR-0017, ADR-0072) | `SignInMethod`, `sign_in_methods` | "Identity" (the word of Supabase and Auth0; "identity provider" keeps its name), "provider account", "login", "credential" (only the password hash) |
| Session | A signed-in period of one account on one device, revocable (ADR-0018) | `Session`, `sessions` | "Token": the token is the session's secret, not the session |
| Bearer session | A session whose token the client receives in the answer and sends in the `Authorization` header, for a client that is not a browser (ADR-0107); the others are cookie sessions | `sessions.transport` = `bearer` | "API key", "access token": it is the session of a person, revocable like any other |
| Client name | What a bearer client says it is when it signs in: platform and device model, shown in a list of sessions (ADR-0107) | `client_name`, `sessions.client_name` | "Device identifier": it identifies nothing, and none is collected |
| Profile | The displayed data of an account (name, avatar), owned by the application (ADR-0072) | `Profile`, `profiles` | "Account": the account is the registration, the profile what others see |
| Account settings | An account's preferences, such as language and time zone (ADR-0016, C04) | `account_settings` | "Preferences", "options" |
| Re-authentication | Proof of a recent sign-in, required before a sensitive action (ADR-0070). The web code calls what a form asks for a "proof of identity" | `IdentityProof`, `useIdentityProof` (web) | "Sudo mode", "step-up" |
| Re-authentication code | The 8 digits sent to the account email of an account with no password, typed back to re-authenticate (ADR-0070). The email calls it a "confirmation code" | `reauthentication_code` | "Token", "link": those are opened, not typed; "one-time password", "OTP" |
| Second factor | What an operator proves besides the password at each sign-in: an authenticator code or a recovery code (ADR-0116) | `foundation_auth.second_factor` | "2FA", "MFA", "OTP" |
| Authenticator code | The six-digit code an authenticator application shows, which changes every 30 seconds (TOTP, ADR-0116) | `check_totp_code` | "Token", "PIN" |
| Recovery code | One of ten single-use codes, shown once, that stand in for the authenticator (ADR-0116) | `use_recovery_code` | "Backup code"; not the enrollment code of an invitation |
| Operator invitation | A pending enrollment of an operator: the emailed link and the enrollment code are both needed to accept it (ADR-0116) | `OperatorInvitation`, `operator_invitations` | An invitation to an organization |
| Enrollment code | The single-use code shown once to who invites an operator, and given to the person by another way than the email of the link (ADR-0116) | `issue_enrollment_code` | "Invitation code", "activation code"; not a recovery code |
| Enrollment | What an invited operator does between accepting the invitation and confirming the authenticator: 30 minutes at most, carried by a cookie of its own (BKO-D44) | `platform/operators/enrollment.py` | "Session": an enrollment opens nothing but its own steps; "onboarding" |
| Access reset | The end of everything an operator signs in with, followed by a new invitation; never by email (ADR-0116, BKO-D50) | `operators reset`, `reset_operator_access` | "Password reset", which is an account's |
| Pending sign-in | An operator's sign-in between the right password and the second factor: 5 minutes at most, carried by a cookie of its own (BKO-D45) | `OperatorPendingSignIn`, `operator_pending_sign_ins` | "Session": it opens the second step and nothing else |
| Operator session | What a completed sign-in opens in the backoffice, ended by 30 minutes without a request, by 12 hours or by the sign-out (ADR-0116) | `OperatorSession`, `operator_sessions` | "Session" alone, which is an account's |
| Fresh proof | A second factor an operator proved less than five minutes ago, at the sign-in or since; a sensitive request needs one (ADR-0116) | `require_fresh_proof`, `second_factor_proved_at` | Re-authentication, which is an account's. "Step-up" only in the contract's address, code and operation identifier (`step-up`, `step_up_required`, `operator_step_up`) |
| Authenticator | An application that shows an operator's codes, and the secret it holds; an operator may have several, one of which always stays (ADR-0116, BKO-D49) | `OperatorFactor` of type `totp`, `own_access.py` | "Device", "token" |
| Operator role | What an operator may do: `support`, `operations` or `lead` (ADR-0117) | `OperatorRole` | Role: a member's level in an organization |

## Organizations

| Term | Meaning | Code name | Not to be confused with / don't use |
|---|---|---|---|
| Organization | The unit that owns business data; every query is scoped by it (ADR-0044) | `Organization`, `organizations`, `organization_id`, `OrganizationContext` | Don't use "tenant", "workspace", "team", "company". Short forms only where decided: `/api/orgs/…`, `/o/{organization_id}` (ADR-0054), storage keys `org/…` (ADR-0055) |
| Personal organization | The organization every account receives at sign-up; never shared, never left (C11) | `is_personal` | "Personal space", "home" |
| Default organization | Where an account lands: the last organization it used, or its personal one otherwise; a navigation hint, never a right (ADR-0054) | `default_organization_id` | The personal organization, which it can be |
| Team organization | Any organization that is not personal | none (`is_personal` false) | "Team" on its own |
| Member | An account belonging to an organization | via `Membership` | "User" |
| Membership | The link between an account and an organization, carrying one role (ADR-0044) | `Membership`, `memberships` | "Seat" |
| Role | A member's level in an organization: owner, admin, member to start (ADR-0044) | `role` | "Group" |
| Owner | The highest role in an organization, and only that (ADR-0044) | `owner` | Not the account a file belongs to: that is the file's account (`files.account_id`) |
| Permission | An action an account may perform on a resource, decided by `can()` (ADR-0045) | `can(account, action, resource)` | "Right", "privilege" (PostgreSQL privileges are a different thing) |
| Invitation | A pending offer to join an organization, accepted by a signed-in account with the invited email (C11) | `invitations` | "Invite" as a noun |

## Data, work and operations

| Term | Meaning | Code name | Not to be confused with / don't use |
|---|---|---|---|
| Item | The example business entity, reference implementation for new features (C03) | `Item`, `items`, `features/items/` | "Record", "entry" |
| File | Stored content with its row in `files` (ADR-0055) | `File`, `files`, `FileStorage` | "Upload", "blob", "document" |
| Purpose | Why a file exists: `attachment`, `export`, or what a project adds (ADR-0055) | `purpose` | "Type" (the detected content type is something else) |
| Attachment | A file attached to an organization's data | `purpose = attachment` | "Account file" |
| Storage quota | What the files of one organization may weigh together, in bytes (ADR-0055) | `StorageLimits`, `storage_quota_reached` | "Quota" alone where a rate limit is also meant (ADR-0085); "disk space", "storage plan" |
| Account file | A file that belongs to an account (the data export), stored under its personal organization (ADR-0055) | `files.account_id` set | "Attachment", "owner" |
| Task | A unit of background work defined in code, idempotent (ADR-0052) | task functions behind the task interface (ADR-0052) | "Job" for the definition |
| Job | One queued execution of a task, a row of the queue (ADR-0053) | Procrastinate's `procrastinate_jobs` | "Task" for the execution |
| Email outbox | The table every email is written to, in the transaction that asks for it, and sent from by a task; its content is cleared once the email is sent or failed (ADR-0041) | `EmailOutbox`, `email_outbox`, `queue_email` | "Mail queue", "email log" |
| Webhook event | A message a provider sends to the application, stored once and processed by a task (ADR-0066) | `WebhookEvent`, `webhook_events` | "Callback", "notification" |
| Webhook delivery | One sending of a webhook event, named by the sender's identifier, which is the same when it is sent again (ADR-0066) | `delivery_id` | An email's delivery, which a delivery event of the email provider reports |
| Undeliverable mark | The record that the email provider could not deliver to an account's address, and why; it counts only while the account has that address (ADR-0041) | `EmailDeliverability`, `email_deliverability`, `undeliverable_mark` | "Blocked address", "blacklist" |
| Audit event | A record of a sensitive action, with a declared action code (ADR-0077) | `audit_events` | "Log", "activity" (Activity is the page that shows them) |
| Actor | Who performed an action: an account, an operator or the system (ADR-0074, ADR-0077) | `actor_type`, `actor_id` | "User" |
| Operator | A person who runs the product: with an operator identity of the backoffice (ADR-0116), or running operations commands with an explicit operator context (ADR-0074) | `Operator`, `operators`; operator context | "Admin": admin is an organization role. Never an account |
| Feature flag | A release flag hiding unfinished work (ADR-0089) | flag list in `core/` | Operational switches and experiments, which this foundation does not define |
