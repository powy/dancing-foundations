# Stored formats

What is written in the database columns that every backend shares, to the byte (CTR-R14, ADR-0121 rule 11, ADR-0122). A row written by one backend is read by another only if these rules hold. The tables are in [`schema.sql`](schema.sql); this file says what their values mean. The test vectors of these formats are in `auth-vectors.json`, written with the slice that builds each format.

This file holds, for now, the formats of the authentication tables and of an operator's second factor. The shapes of the account settings and of the outbox are added by the slices that create them.

## Identifiers and instants

- An identifier is a UUID of version 7 (ADR-0084), made by the application with one helper; no table generates one. It is stored in a `uuid` column. Where a UUID appears inside a text, it is written lowercase, with hyphens, thirty-six characters.
- An instant is a `timestamptz`, read and written in UTC (ADR-0063). The recording date of a log line (`auth_events.recorded_at`) is set by the database and cannot be supplied.

## Account email

`accounts.email` and `auth_tokens.email` hold the **normalized** form of an address, applied before every comparison and every write. The steps, in order:

1. Remove the whitespace (Unicode `White_Space`) at both ends.
2. Convert to Unicode normalization form NFC.
3. Convert to lowercase with the **full**, language-independent Unicode default case mapping (including its special cases, as Python's `str.lower` does: `İ` becomes `i` followed by U+0307), at the Unicode version of the runtime.
4. Convert to NFC again, since lowercasing can undo it.
5. Refuse the address unless it holds exactly one `@`, with at least one character before it and one after, and at most 254 bytes in UTF-8.

Every email goes to the stored normalized address, never to the submitted text. Nothing else changes: no removal of dots or of a `+tag`, no change of the domain, no encoding of an international domain name. Examples:

| Submitted | Normalized |
| --- | --- |
| `Ada@Example.ORG` | `ada@example.org` |
| `  ada@example.org ` | `ada@example.org` |
| `Ada.Lovelace+news@Example.org` | `ada.lovelace+news@example.org` |
| `ÉLISE@exemple.fr` (precomposed or `E` plus U+0301) | `élise@exemple.fr` (precomposed) |
| `ada@@example.org`, `@example.org`, `ada.example.org` | refused |

`contract/auth-vectors.json` holds these as `addresses`: each has the `submitted` text and its `normalized` form (`null` when refused), and a vector that is accepted says whether the application can send an email to it (`sendable`: its normalized form is a plain ASCII address). The package's own test reads every vector; the conformance suite sends those it can observe (`CONF-AUTH-040`).

The database checks the part it can (`ck_accounts_email_is_normalized`, `ck_auth_tokens_email_is_normalized`: trimmed, lowercase, an `@` after the first character, at most 254 bytes); the unique constraint `uq_accounts_email` makes an address belong to at most one account. An anonymized account (ADR-0072) has the address `deleted-<account id>@invalid`, which is unique and cannot receive mail.

## Status values

| Column | Values |
| --- | --- |
| `accounts.status` | `active`, `blocked`, `being_deleted` |
| `sessions.transport` | `cookie`, `bearer` |
| `sessions.aal` | `1`, `2`, `3` (a bigint, as Squawk asks for any integer: the authentication assurance level) |
| `auth_tokens.purpose` | `sign_up`, `oidc_sign_up`, `email_change`, `password_reset`, `reauthentication_code` |
| `auth_events.actor_type` | `account`, `system` |

A new value is added by a migration that changes the check constraint (`ck_<table>_<column>_known`), with its entry here. `auth_factors.type` is not constrained: a second factor is added without a migration (ADR-0017).

`sessions.client_name` is the name a bearer client gave of itself at sign-in (platform and device model, `Pixel 9, Android 16`; ADR-0107): 1 to 100 characters (code points) with no white space at its ends and no control character (U+0000 to U+001F, U+007F). The database checks the length (`ck_sessions_client_name_length`). It is text to show, never an identifier of a device, and nothing is decided from it. It is empty for a cookie session.

## Sign-in methods

A row of `sign_in_methods` is identified by `(issuer, subject)`, never by an address (ADR-0070).

- The **local** method (a password) has the issuer `local` and, as its subject, the account's identifier written as a text (lowercase, hyphenated), which the database checks (`ck_sign_in_methods_local_subject_is_account_id`). It never holds the address, which can change. `local` cannot be the issuer of an external provider, whose issuer is a URL.
- Its password is one row of `credentials`, whose key is the method's identifier and which is deleted with the method.

## Password hash

`credentials.password_hash` is a PHC string of Argon2id (`$argon2id$v=19$m=<memory in KiB>,t=<iterations>,p=<lanes>$<salt>$<hash>`, base64 without padding), verified with the parameters the string carries. The database only checks that it starts with `$argon2id$`. 

The parameters of a new hash are these settings (`contract/settings.md`), whose defaults are OWASP's minimum configuration for Argon2id:

| Setting | Parameter | Default |
| --- | --- | --- |
| `APP_ARGON2_MEMORY_KIB` | `m`, memory in KiB | `19456` (19 MiB) |
| `APP_ARGON2_TIME_COST` | `t`, iterations | `2` |
| `APP_ARGON2_PARALLELISM` | `p`, lanes | `1` |

- The version is `v=19` (Argon2 1.3), the salt is 16 random bytes and the hash 32 bytes, as the library's defaults give them.
- The password is hashed as its UTF-8 bytes, exactly as typed: never truncated, trimmed or normalized.
- A stored hash keeps the parameters it was made with. When it verifies and they differ from the settings, the password is hashed again with the settings, and the new string replaces the old one in the same sign-in.
- An unknown account costs about the work of a known one: the submitted password is verified against a hash of a random password made at start with the same parameters.
- `APP_ARGON2_MEMORY_BUDGET_MIB` and `APP_ARGON2_PROCESSES` do not change a stored value: they size how many hashes a process computes at once (budget ÷ memory of one hash ÷ processes, at least 1).
- `contract/auth-vectors.json` holds passwords with their PHC strings (`passwords`): each verifies, and the same password with a character added does not.

## Session and single-use tokens

A session token and a single-use token (`auth_tokens`) are made the same way:

1. 32 bytes from the system's secure random generator.
2. Sent to the client, or put in a link, as **base64url without padding** (43 characters).
3. Stored as the **SHA-256 of the 32 bytes** (not of the encoded text), in a `bytea` column of exactly 32 bytes (`token_hash`, `ck_<table>_hash_is_32_bytes`), unique.

The token is never stored, logged or returned after the response that issues it. A session's absolute expiry is `sessions.expires_at`; its idle expiry is `last_seen_at` plus the configured delay of its `transport`, so it is not stored. A single-use token is consumed by one statement that sets `consumed_at` where it is null and `expires_at` is in the future; a token with `consumed_at` set, or expired, is refused.

`auth_tokens` rows by purpose:

| Purpose | `account_id` | `email` | `language` |
| --- | --- | --- | --- |
| `sign_up` | empty: no account exists before its address is verified | the address to verify | the interface language of the email, a BCP 47 tag of an enabled language (`en`, `fr`) |
| `oidc_sign_up` | empty, like `sign_up` | the address the provider announced as verified, to verify with our own link | as `sign_up`; the row also holds the provider's `issuer`, the person's `subject` (which become the account's sign-in method when the link is used) and `browser_hash`, the SHA-256 of a token as above held by the browser that signed in, which must send it when the link is used |
| `email_change` | the account | the new address | empty |
| `password_reset` | the account | the account's address | empty |
| `reauthentication_code` | the account | the account's address, which the code was sent to | empty |

A **re-authentication code** (ADR-0070) is not a token as above: a person types it, so it is 8 decimal digits from the system's secure random generator, leading zeros kept. Its `token_hash` is the SHA-256 of 40 bytes: the 16 bytes of the identifier of the session that asked, the 16 bytes of the row's own `id`, then the 8 digits in ASCII. The session's identifier makes the code useless in any other session, and the row's keeps two equal codes from having the same hash. For the session `019b4f3e-0000-7000-8000-000000000001`, the row `019b4f3e-0000-7000-8000-000000000002` and the code `00001234` it is `54c55694baaac1289048ed9106febb1cd15ed31ca16eb263481bc81d4c924d81`. So few digits can be found from the hash by trying them all: what protects the code is its short life, its single use, the session it is bound to and the limit on attempts, not the hash. An account has at most one usable code, the last one asked for: asking again consumes the earlier ones.

The database enforces that `account_id` is empty exactly when the purpose is `sign_up` or `oidc_sign_up`, and that `issuer`, `subject` and `browser_hash` are set exactly for `oidc_sign_up` (`ck_auth_tokens_provider_matches_purpose`). A pending sign-up holds no password.

## Second factor

The formats of an operator's second factor (ADR-0116, BKO-D41). The columns that hold them are under "Operators", below.

**Authenticator code (TOTP, RFC 6238).** The secret is 20 bytes from the system's secure random generator. A code is six ASCII digits, computed with HMAC-SHA-1 over a time step: the whole number of 30-second periods since the Unix epoch.

- A submitted code is compared with the codes of the current step, the one before and the one after. Any other form (a space, another digit script, another length) is refused.
- The step of the last accepted code is stored. Only a later step is accepted, so a code works once. When a code matches several steps, the latest is the one stored.

**Authenticator secret.** It is never stored in clear, but as two values:

| Value | Form |
| --- | --- |
| The encrypted secret | 48 bytes: a random 12-byte nonce, the 20 encrypted bytes, the 16-byte tag. The algorithm is AES-256-GCM; the additional data is the ASCII text `totp-secret:` followed by the factor's identifier (lowercase, hyphenated), so a value copied to another factor's row cannot be read |
| The key identifier | 16 characters: the first 8 bytes of the SHA-256 of the 32-byte key, in lowercase hexadecimal. It says which key reads the value, so a new key can be added while the older one still reads what it encrypted |

A value that no known key reads is a fault of the configuration or of the row, never a wrong code.

**Recovery code.** Ten are made at once, and replace the ones the operator had.

1. 15 bytes (120 bits) from the system's secure random generator.
2. Shown once, in base32 (RFC 4648, `A` to `Z` and `2` to `7`): 24 characters, in six groups of four joined by `-`.
3. Stored as the **SHA-256 of the 15 bytes** (32 bytes). No slow hash is needed: the code is random and too long to guess.

A submitted code is read without its spaces (U+0020) and hyphens, with ASCII lowercase letters taken as uppercase; what is left must be exactly 24 characters of the alphabet. A code that was used is never accepted again.

`contract/auth-vectors.json` holds these as `totp_codes` (`accepted_step` is `null` when the code is refused; the first six are RFC 6238's, cut to six digits, and the last two are a code that two steps share), `totp_secrets` and `recovery_codes` (`sha256_hex` is `null` when the text is not a recovery code).

**Enrollment code.** The code an operator's invitation asks for beside its emailed link has the form, the reading and the stored hash of a recovery code.

## Operators

An operator is an identity of its own, tied to no account (ADR-0116). The six tables are the application's; no foreign key joins them to another table.

- `operators`: `email` is the normalized form of "Account email", unique among operators (`uq_operators_email`), of which the database holds what it can (`ck_operators_email_is_normalized`); the same address may also be an account's. `role` is `support`, `operations` or `lead` (`ck_operators_role_is_known`). `status` is `invited` until the enrollment ends with a confirmed authenticator, then `active` or `suspended` (`ck_operators_status_is_known`); `suspended_at` is set exactly when it is `suspended`. `display_name` is 1 to 100 characters, with no space at either end and no line break or other control character (the database holds only that it is not empty). `language` is a language code the application offers. `invited_by` is the operator who invited, and empty for one created from the command line. `version` starts at 1 and grows by 1 with every change, a sign-in not being one. `last_sign_in_at` is empty before the first sign-in.
- `operator_credentials`: one row per operator who has a password, `password_hash` in the format of "Password hash".
- `operator_factors`: `type` says which columns hold (`ck_operator_factors_data_follows_type`). For `totp`, `encrypted_secret` and `key_id` are the two values of "Authenticator secret", and `last_accepted_step` is empty until a first code is accepted: an authenticator is not confirmed before, and proves nothing. An operator may have several confirmed, never none once `active`, and at most one that is not. For `recovery_codes`, at most one row per operator, `recovery_code_hashes` holds the hashes of the codes not used yet: ten when they are made, one fewer after each use.
- `operator_sessions`: `token_hash` as for a session of an account, replaced at each fresh proof by the hash of a new token; `second_factor` is `totp` or `recovery_code`, the one that signed in; `second_factor_proved_at` is the instant of the last fresh proof, the sign-in being the first: a sensitive request is refused once it is 5 minutes old; `expires_at` is the absolute expiry, 12 hours after the sign-in unless a setting shortens it; the idle expiry is `last_seen_at` plus 30 minutes, or the shorter delay of its setting. `last_seen_at` is written when it is a minute old. The cookie `__Host-operator-session` carries the token. A session that ends before is deleted, so no column says it was revoked.
- `operator_pending_sign_ins`: a sign-in whose password was right and whose second factor is awaited. `token_hash` is the SHA-256 of a token as above, which the cookie `__Host-operator-sign-in` carries; `expires_at` is 5 minutes after `created_at`. The second factor deletes the row in the transaction that writes the session. An operator may have several.
- `operator_invitations`: `token_hash` is the SHA-256 of the link's token (a token as above), `enrollment_code_hash` that of the enrollment code. Both expire at `expires_at`, 24 hours after the creation. The acceptance sets `accepted_at` and puts in `token_hash`, in the place of the link's, the hash of a new token: that of the enrollment, which the cookie `__Host-operator-enrollment` carries. The enrollment is open for 30 minutes after `accepted_at`, while the operator is `invited`. At most one of `accepted_at` and `revoked_at` is set, and an operator has at most one invitation with neither (`uq_operator_invitations_one_open_per_operator`), expired or not.

A reset of an operator's access deletes their rows in `operator_credentials`, `operator_factors`, `operator_sessions`, `operator_pending_sign_ins` and `operator_invitations`, then writes the status `invited` and one new invitation. The accepted invitations go too: an enrollment is open while its operator is `invited`, so one accepted less than 30 minutes before would open again.

The application role has only the rights the code uses so far: read and insert in `operators`, and update of `status`, `version`, `updated_at` and `last_sign_in_at`; read, insert and delete in `operator_invitations`, and update of `accepted_at` and `token_hash`; read, insert and delete in `operator_factors`, and update of `last_accepted_step` and `recovery_code_hashes`; read, insert and delete in `operator_credentials`, and update of `password_hash` and `updated_at`; read, insert and delete in `operator_sessions`, and update of `last_seen_at`, `second_factor_proved_at` and `token_hash`; read, insert and delete in `operator_pending_sign_ins`.

## Exchanges with an identity provider

A row of `oidc_exchanges` is the server-side record of one sign-in or re-authentication through an external provider (ADR-0017). It is never kept in the session cookie.

| Column | Value |
| --- | --- |
| `state_hash` | The key: the SHA-256 of the 32 bytes of the `state` sent to the browser, which is a token as above (43 characters). Only the hash is stored. |
| `purpose` | `sign_in`, `reauthenticate` or `link` (`ck_oidc_exchanges_purpose_known`). |
| `nonce`, `code_verifier` | Two tokens as above (43 characters each); the verifier is the PKCE verifier of the S256 challenge sent to the provider. |
| `browser_hash` | The SHA-256 of a token as above that the browser which started the exchange holds in a cookie of its own; a return that does not carry it finds nothing (`ck_oidc_exchanges_browser_hash_is_32_bytes`). |
| `session_id` | The session a re-authentication or a linking starts from, and nothing for a sign-in (`ck_oidc_exchanges_session_matches_purpose`); the row is deleted with the session. |
| `created_at`, `expires_at` | The instants of the start and of the expiry, 10 minutes later. |
| `consumed_at` | Set by the one statement that consumes the row, where it is empty and `expires_at` is ahead; a row that has it is never used again. |

The sign-in method of an external provider has the provider's issuer address as `issuer` and the `sub` of its identity token as `subject`.

## Terms acceptance

`terms_acceptances` is the application's table (ADR-0072), not the authentication package's: one row per account and version of the terms of use the account accepted (C09). Its key is (`account_id`, `version`), so the history the data export lists (C08) is kept and an acceptance is never changed, only added.

- `version` is the text of the setting `APP_TERMS_VERSION` in force when the person accepted: letters, digits, `.`, `_` and `-`, 1 to 64 characters, never empty (`ck_terms_acceptances_version_not_empty`). A new text of the terms is a new version.
- `accepted_at` is the application's instant of the request (`timestamptz`, UTC).
- A row is written in the transaction that creates the account, in the same statement block as the account itself; no row exists for an account that did not accept.

## Profile, organizations and memberships

These are the application's tables (ADR-0072, ADR-0044), not the authentication package's. A sign-up that completes writes all of them in the transaction that creates the account, so an account never exists without its profile, its personal organization and the owner's membership.

- `profiles` has one row per account (`account_id`, the key). `display_name` is empty (`NULL`) until the person gives one, and never an empty string (`ck_profiles_display_name_not_empty`). `version` (`ck_profiles_version_positive`) starts at 1, and each change of the profile adds 1 in the statement that checks it (ADR-0067). `created_at` and `updated_at` are `timestamptz`, UTC. No avatar column exists until the file storage does.
- `organizations` holds `id`, `is_personal`, `personal_account_id`, `name` and `created_at`. A personal organization has `is_personal` true, the account it belongs to in `personal_account_id` and no name: the interface writes its name in the account's language (ADR-0054). The database holds the flag and the account together (`ck_organizations_personal_has_its_account`), a personal organization to no name and any other to a non-empty one (`ck_organizations_name_follows_the_kind`), and an account to at most one personal organization (`uq_organizations_personal_account_id`).
- `memberships` holds `id`, `organization_id`, `account_id`, `role` and `created_at`. `role` is `owner`, `admin` or `member` (`ck_memberships_role_is_known`); an account has at most one membership per organization (`uq_memberships_organization_id_account_id`), and `UNIQUE (organization_id, id)` is there for the composite references of ADR-0044. The personal organization's one membership is its account's, as `owner`.
- The application role may read, insert and delete in these three tables. It may update `display_name`, `version` and `updated_at` of a profile, `name`, `version` and `updated_at` of an organization, and `role` of a membership, and no other column.

## Account settings

`account_settings` (ADR-0016, C04) has at most one row per account: `account_id` (the key), `version`, `document` and `updated_at` (`timestamptz`, UTC). No row exists until the account saves a first change; an account with none reads the defaults, at version 1.

- `version` is an integer of 1 or more (`ck_account_settings_version_positive`). The first change writes the row at version 2, and every later change adds 1, in the statement that checks the version it started from: a row at another version is not written. It is the number in the `ETag` (`"2"`, quoted) and in the `version` member of the response.
- `document` is a JSON object (`ck_account_settings_document_is_an_object`) that holds only the settings the person set, never the defaults: `theme` (`light`, `dark` or `system`), `language` (a language code the application offers), `time_zone` (an IANA name), `product_emails` (a boolean). Clearing `language` or `time_zone` removes the key, so the setting reads its default again. A key the code does not know is kept, and written back, when another setting is saved; it is never shown.
- The application role may read, insert and update the table.

## Audit events

`audit_events` (ADR-0077) is the business log of what happened in an organization. It is append-only like `auth_events`: the application role may read and insert, never change or delete a line; a line is removed only by the function `purge_audit_events`, which takes the lines recorded more than 12 months ago and at most 10 000 per call (ADR-0079, ADR-0081). No foreign key points to or from it, so deleting an organization or an account never erases its events.

Columns: `id`; `occurred_at` (the application's clock) and `recorded_at` (the database's, overwritten on every insert); `actor_type` (`account`, `operator` or `system`: `ck_audit_events_actor_type_known`) and `actor_id`; `organization_id` (empty for an account-level action); `action`; `target_type` and `target_id`; `operation_id`; `details`, a JSON object (`ck_audit_events_details_is_object`) holding only the fields its action allows; `request_id` and `trace_id`. The index `ix_audit_events_organization_id_occurred_at_id` serves the cursor pagination of an organization's events.

An event never carries an address, a name, a token or a hash: people and things are referenced by identifier. The codes written so far, with the actor type `account` (and `system` where said) and the organization in `organization_id`:

| Action | When | Target | Allowed `details` fields |
| --- | --- | --- | --- |
| `organization.created` | A team organization is created | `organization` | none |
| `organization.renamed` | A name is changed (not when nothing changed) | `organization` | none |
| `organization.deleted` | A team organization is deleted; not visible to customers | `organization` | none |
| `membership.invited` | An invitation is sent | `invitation` | `role` |
| `membership.invitation_resent` | An open invitation is sent again | `invitation` | `role` |
| `membership.invitation_revoked` | An open invitation is revoked | `invitation` | `role` |
| `membership.invitation_accepted` | An invitation is accepted | `invitation` | `role` |
| `membership.role_changed` | A member's role changes (not when it is the role already held) | `account` | `previous_role`, `role` |
| `membership.removed` | An owner or admin removes a member | `account`, the member removed | `role`, the one held |
| `membership.left` | A member leaves, or an account being deleted is taken out of an organization | `account`, the member | `role`, the one held |
| `account.deletion_requested` | A person asked to delete the account, or the inactivity task did (actor type `system`, no actor: the account was warned and stayed inactive, C08), and it was blocked; no organization; not visible to customers | `account` | none |
| `account.deletion_completed` | The task that completes the deletion finished; no organization; not visible to customers; same `operation_id` as the request | `account` | none |
| `account.deletion_failed` | The task that completes the deletion gave up (its last attempt failed or was aborted, or its worker died during it); no organization; not visible to customers; same `operation_id` as the request, or as the resumption that gave up; the account stays blocked and is resumed | `account` | none |
| `export.requested` | A person asked for the export of their data; the organization is their personal one | `account` | none |
| `export.completed` | The archive was stored and can be downloaded; same `operation_id` as the request | `account` | none |
| `export.failed` | The archive was not delivered; same `operation_id` as the request, except when the new request that replaces a lost one writes it (`interrupted`), which has none | `account` | `reason`: `too_large`, `access_revoked`, `interrupted` (the task's last attempt was aborted or its worker died during it, or it never finished and a new request replaced it) or `error` |
| `ops.account_blocked` | An operator blocked an active account: its sessions and links were deleted and the open invitations it sent revoked; no organization; not visible to customers | `account` | the operation details |
| `ops.account_unblocked` | An operator gave a blocked account its sign-in back; the invitations it sent that were still open were revoked | `account` | the operation details |
| `ops.sessions_revoked` | An operator deleted every session of an account | `account` | the operation details |
| `ops.account_deletion_started` | An operator started an account's deletion (the account is blocked, the task queued); same `operation_id` as the task's completion | `account` | the operation details |
| `ops.job_retry_requested` | An operator asked the queue to run a failed or stalled job again; written before the engine acts | none | the operation details, `job_id` (a number), `task` |
| `ops.job_cancel_requested` | An operator asked the queue to cancel a job that had not started; written before the engine acts | none | the operation details, `job_id`, `task` |
| `access.operator_invitation_accepted` | An invited operator accepted with the link and the enrollment code, and chose a password; the operator is the actor (`actor_id`) and the target; no organization; not visible to customers | `operator` | none |
| `access.operator_enrolled` | The operator confirmed their authenticator, received the recovery codes and is active; same actor and target | `operator` | none |
| `access.operator_signed_in` | An operator gave the password and the second factor, and a session was opened; same actor and target | `operator` | `second_factor` (`totp` or `recovery_code`) |
| `access.operator_password_changed` | An operator changed their own password, which ended their other sessions; same actor and target | `operator` | none |
| `access.operator_authenticator_added` | A signed-in operator confirmed one more authenticator; same actor and target | `operator` | none |
| `access.operator_authenticator_removed` | An operator removed one of their own authenticators; same actor and target | `operator` | none |
| `access.operator_recovery_codes_replaced` | An operator generated new recovery codes; same actor and target | `operator` | none |
| `access.operator_sessions_revoked` | An operator ended their own other sessions; same actor and target | `operator` | none |
| `ops.operator_invited` | An operator was created and invited; no organization; not visible to customers | `operator` | the operation details, `role` (`support`, `operations` or `lead`) |
| `ops.operator_access_reset` | An operator's access was reset and they were invited again; no organization; not visible to customers | `operator` | the operation details |

Except where a line says otherwise, `role` is `owner`, `admin` or `member`. When an account's deletion takes the last owner out of an organization that gained members since the request, the earliest member is named owner: `membership.role_changed` with the actor type `system` and no actor.

The `ops.*` codes (ADR-0074) are written by the operations command line, with the actor type `operator` and no `actor_id`: who acted is only what the operator declared. The operation details are `operator` (a handle: lowercase letters, digits, dots, dashes and underscores, 1 to 64 characters), `identity` (always `declared`), `environment` (`development`, `test` or `production`) and `reason` (3 to 500 characters, written by the operator, who is told to put no personal data in it). Every `ops.*` event carries an `operation_id`.

## Authentication events

`auth_events` is append-only: the application role may read and insert, never change or delete a line; a line is removed only by the function `purge_auth_events`, which takes the lines recorded more than 12 months ago and at most 10 000 per call (ADR-0079, ADR-0081). No foreign key points to or from it. Columns follow `audit_events` (ADR-0077), without `organization_id`, with `recorded_at` added and the actor types `account` and `system` only: `occurred_at` is the application's clock, `recorded_at` the database's; `actor_id` is empty when the actor is unknown (a failed sign-in for an address with no account); `details` is a JSON object (`ck_auth_events_details_is_object`) holding only the fields its action allows.

An event never carries an address, a password, a token or a hash. The codes of the first sign-up and sign-in path:

| Action | When | Allowed `details` fields |
| --- | --- | --- |
| `auth.sign_up_completed` | a password was chosen with a valid link, or the link of a provider's first arrival was used, and the account was created | none |
| `auth.sign_in_succeeded` | a sign-in created a session | `method` (`local`, `oidc`) |
| `auth.sign_in_failed` | a sign-in was refused, whatever the reason | `method` (`local`, `oidc`) |
| `auth.sign_out` | a session was ended by its owner | none |
| `auth.sign_out_everywhere` | a session's owner ended every session of the account, at least one being deleted | none |
| `auth.password_reset_completed` | a password was replaced with a valid reset link, and the account's sessions were ended | none |
| `auth.reauthenticated` | a session's owner gave the password again, signed in again at the provider or gave the code sent to the account's address, and the session's `reauthenticated_at` was set | `method` (`local`, `oidc`, `email_code`) |
| `auth.reauthentication_failed` | a re-authentication was refused for a wrong password, an account with none, a provider's return that did not prove it, or a code that is not the usable one | `method` (`local`, `oidc`, `email_code`) |
| `auth.sign_in_method_linked` | a signed-in account added the sign-in method of a provider, after a recent proof and a new sign-in at that provider | `method` (`oidc`) |
| `auth.sign_in_method_link_failed` | a linking was refused: a return that did not prove it, a stale proof, or an identity that an account already holds | `method` (`oidc`) |
| `auth.email_change_requested` | a signed-in account asked for a new address, and a link was stored | none |
| `auth.email_changed` | the link sent to the new address was used and the account's `email` was replaced | none |
| `auth.account_deletion_started` | the account became `being_deleted`: its sessions and tokens were deleted | none |
| `auth.account_deleted` | the package's data of a `being_deleted` account was deleted and its address anonymized | none |

A code is added by the slice that writes it, with its allowed fields, here.

## Activity of an account

`accounts.last_active_at` is the instant of the account's last sign-in, or of the last use of one of its sessions, written at most once a day; it never moves backward. It is empty for an account that nothing has measured yet: the application's daily task dates such an account at its first run, so its inactivity delay starts then. `accounts.inactivity_warned_at` is the instant the account was warned that it would be deleted for inactivity (C08, ADR-0079); it is empty when there was no warning, and any activity empties it, which cancels the deletion. Both are for the inactivity deletion only: they are never shown to a person.
