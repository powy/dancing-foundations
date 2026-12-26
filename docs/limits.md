# Limits

Every limit a person, a client of the API or an operator can meet, with its default and what happens when it is reached.

- **Set by** names a setting, which an operator changes, or a constant and its file, which a project changes in the code. [contract/settings.md](../contract/settings.md) says what each setting means and the values it accepts. Settings are read at start: change the variable, then restart the API and the worker. A new life of a session or of a link applies to those created after that; the other settings apply at once.
- **A new limit adds its line here**, in the same change. A test compares each default with the setting or the constant, and fails when a setting is neither here nor in the test's list of settings that are not limits.
- **Left out:** the capacity and the timeouts of a process ([contract/settings.md](../contract/settings.md), [connection-budget.md](connection-budget.md)), the sizes of internal batches, the bounds on values a client only sends back as it received them (cursors, link tokens) or picks from a list (language, time zone), the life of a direct upload's address (no use of files is direct yet), the life of the choice about cookies (none is optional yet), and how long each table keeps its rows (`backend/src/app/core/retention.py`, ADR-0079).

An answer is written as its status and its problem code. A field over its length is `422` `validation_failed`, with the field in `errors`.

## Storage and files

| Limit | For whom | Default | Set by | When it is reached |
| --- | --- | --- | --- | --- |
| Storage quota (bytes stored) | Organization, personal ones included | 1 GiB | `APP_STORAGE_MAX_BYTES_PER_ORGANIZATION` | `409` `storage_quota_reached`; the item page says the organization has no room left |
| Open uploads (announced, not finished) | Organization | 50 uploads | `APP_STORAGE_MAX_PENDING_UPLOADS_PER_ORGANIZATION` | `409` `conflict` for one more, until one finishes, is refused or is cleaned up |
| Size of an attached file | File | 25 MiB | `UPLOAD_POLICIES["item_attachment"].max_size` in `backend/src/app/platform/files/policies.py` | `413` `payload_too_large`, when it is announced or as soon as the content passes it |
| Files attached to an item | Item | 20 files | `APP_ITEM_ATTACHMENTS_MAX` | `409` `attachment_limit_reached` |
| Time to finish an upload, from the start of its sending, else from its announcement | File | 24 hours | `PENDING_UPLOAD_DELAY` in `backend/src/app/core/retention.py` | The next hourly cleanup removes it, and the person starts again: `404` `not_found` for a later request, `409` `conflict` for a content still on its way |
| Time to attach an uploaded file | File | 24 hours | `UNATTACHED_FILE_DELAY` in `backend/src/app/core/retention.py` | The next hourly cleanup removes it; attaching it is then `422` `validation_failed` on `file_id` |
| Age of an object with no row before it counts as an orphan | Operator, `files reconcile` and the diagnostics | 24 hours | `ORPHAN_OBJECT_GRACE` in `backend/src/app/core/retention.py` | It is counted as an orphan; nothing is deleted. Before that, `files reconcile` counts it apart, as too recent |

**Types of an attached file:** PDF, PNG, JPEG, GIF, WebP and plain text. Another one is `415` `unsupported_media_type`, for the announced type and again for the type found in the content.

**What counts in the bytes stored** (ADR-0055): a file that is ready, for its real size, attached to an item or not; and an open upload, for the size it announced. **What does not:** a data export, so a full organization never prevents a person from exporting their data, and a file being deleted, which frees its room at once.

**When it is checked:** when the upload is announced, and again when the file would become ready, with its real size. An upload refused the second time is removed. Two uploads at the same moment never pass the limit together. The storage itself can hold more than the limit: open uploads not checked yet, files waiting to be removed, and data exports. When an upload would pass both the bytes and the number of open uploads, the answer is the one for the bytes.

**How an operator changes them:** the two settings hold for every organization; there is no value per organization. **Lowering them deletes nothing:** an organization over the new limit keeps and downloads its files, and stores nothing more until it is under it again. An upload that was open when the bytes were lowered is refused at its end if it no longer fits; one over the new number of open uploads may still finish.

## Rate limits

Each limit counts attempts in a fixed window, the refused ones included (ADR-0085); one refused for its client address, or for the account of an email change, does not count against the other limits. Unless the line says otherwise, the attempt over it is `429` `too_many_requests` with `Retry-After`, the seconds until the next window. Around the change of window, up to twice the number can pass. An IPv6 client is counted by its /64 network. Behind a proxy missing from `APP_TRUSTED_PROXY_ADDRESSES`, every client shares one counter: correct that setting rather than raise a limit. "Silence" means the usual answer, with nothing sent, so nobody learns whether the address has an account: `202`, or for a person coming back from a provider the usual redirect to the sign-in page.

| Limit | For whom | Default | Set by | When it is reached |
| --- | --- | --- | --- | --- |
| Sign-in, by address and email | Client address with one submitted email | 5 attempts in 15 minutes | `APP_RATE_LIMIT_SIGN_IN_PAIR_MAX`, `APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS` | `429` |
| Sign-in, by email | Submitted email, from any address | 10 attempts in 15 minutes | `APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX`, `APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS` | `429`, whether or not the email has an account |
| Sign-in, by address | Client address; starting a sign-in, a re-authentication or a linking with a provider counts too | 30 attempts in 15 minutes | `APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX`, `APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS` | `429` |
| Sign-up, by address | Client address | 10 requests in 1 hour | `APP_RATE_LIMIT_SIGN_UP_ADDRESS_MAX`, `APP_RATE_LIMIT_SIGN_UP_WINDOW_SECONDS` | `429`; for a person coming back from a provider, silence |
| Sign-up, by email | Submitted email, or the one a provider announces | 3 requests in 1 hour | `APP_RATE_LIMIT_SIGN_UP_EMAIL_MAX`, `APP_RATE_LIMIT_SIGN_UP_WINDOW_SECONDS` | Silence |
| Password reset, by address | Client address | 10 requests in 1 hour | `APP_RATE_LIMIT_RESET_ADDRESS_MAX`, `APP_RATE_LIMIT_RESET_WINDOW_SECONDS` | `429` |
| Password reset, by email | Submitted email | 3 requests in 1 hour | `APP_RATE_LIMIT_RESET_EMAIL_MAX`, `APP_RATE_LIMIT_RESET_WINDOW_SECONDS` | Silence |
| Re-authentication by password or emailed code, by account | Account, all its sessions together; right answers count too | 5 attempts in 15 minutes | `APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX`, `APP_RATE_LIMIT_REAUTHENTICATE_WINDOW_SECONDS` | `429` |
| Re-authentication by password or emailed code, by address | Client address | 30 attempts in 15 minutes | `APP_RATE_LIMIT_REAUTHENTICATE_ADDRESS_MAX`, `APP_RATE_LIMIT_REAUTHENTICATE_WINDOW_SECONDS` | `429` |
| Request of a re-authentication code, by account | Account, all its sessions together | 5 requests in 1 hour | `APP_RATE_LIMIT_REAUTHENTICATION_CODE_ACCOUNT_MAX`, `APP_RATE_LIMIT_REAUTHENTICATION_CODE_WINDOW_SECONDS` | `429` |
| Request of a re-authentication code, by address | Client address | 10 requests in 1 hour | `APP_RATE_LIMIT_REAUTHENTICATION_CODE_ADDRESS_MAX`, `APP_RATE_LIMIT_REAUTHENTICATION_CODE_WINDOW_SECONDS` | `429` |
| Email change, by account | Account, all its sessions together | 5 requests in 1 hour | `APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX`, `APP_RATE_LIMIT_EMAIL_CHANGE_WINDOW_SECONDS` | `429` |
| Email change, by new email | New email, from any account | 3 requests in 1 hour | `APP_RATE_LIMIT_EMAIL_CHANGE_EMAIL_MAX`, `APP_RATE_LIMIT_EMAIL_CHANGE_WINDOW_SECONDS` | Silence |
| Attempts of an operator, by email or by operator | Submitted email for the password; operator for the second factor of the sign-in and for a fresh proof, each counted apart; right answers count too | 5 attempts in 15 minutes | `APP_RATE_LIMIT_OPERATOR_ATTEMPT_MAX`, `APP_RATE_LIMIT_OPERATOR_WINDOW_SECONDS` | `429` |
| Attempts at an operator's password, by address | Client address, whatever the emails | 30 attempts in 15 minutes | `APP_RATE_LIMIT_OPERATOR_ADDRESS_MAX`, `APP_RATE_LIMIT_OPERATOR_WINDOW_SECONDS` | `429` |
| Invitations sent or sent again, in one organization | Member, in that organization | 30 invitations in 1 hour | `APP_RATE_LIMIT_INVITATION_MAX`, `APP_RATE_LIMIT_INVITATION_WINDOW_SECONDS` | `429` |
| Invitations sent or sent again, everywhere | Account, all its organizations together | 60 invitations in 1 hour | `APP_RATE_LIMIT_INVITATION_SENDER_MAX`, `APP_RATE_LIMIT_INVITATION_WINDOW_SECONDS` | `429` |
| Requests to an organization the account is not in | Account; its requests to its own organizations never count | 30 requests in 15 minutes | `APP_RATE_LIMIT_ORGANIZATION_REFUSAL_MAX`, `APP_RATE_LIMIT_ORGANIZATION_REFUSAL_WINDOW_SECONDS` | `429` in place of the `404` `not_found` |

When the counters cannot be read or written, or when production has no `APP_RATE_LIMIT_SECRET`, these requests are `503` `service_unavailable`, except those to an organization the account is not in, which keep their `404`, and the return from a provider, which goes back to the sign-in page.

## Organizations and invitations

| Limit | For whom | Default | Set by | When it is reached |
| --- | --- | --- | --- | --- |
| Team organizations, created or joined | Account; the personal organization does not count | 20 organizations | `APP_MAX_ORGANIZATIONS_PER_ACCOUNT` | `409` `organization_limit_reached` on creating one; accepting an invitation is never refused for it |
| Life of an invitation link | Invitation | 7 days | `APP_INVITATION_LIFETIME_SECONDS` | `400` `invalid_link`; sending it again makes a new link |

An organization has one open invitation per email: inviting the same address again is `409` `conflict` until the invitation is accepted, revoked or expired.

## Accounts and sign-in

| Limit | For whom | Default | Set by | When it is reached |
| --- | --- | --- | --- | --- |
| Shortest password | Account, when a password is chosen | 12 characters | `APP_PASSWORD_MINIMUM_LENGTH` | `422` `validation_failed` on `password` |
| Longest password | Account | 1,024 characters | `MAXIMUM_LENGTH` in `packages/auth/src/foundation_auth/password_policy.py` | `422` `validation_failed` on `password` |
| Life of a session | Session | 90 days | `APP_SESSION_ABSOLUTE_LIFETIME_SECONDS` | `401` `unauthenticated`: the person signs in again |
| Life of a session without a request | Session | 14 days | `APP_SESSION_IDLE_LIFETIME_SECONDS` | `401` `unauthenticated`: the person signs in again. The use of a session is recorded every 5 minutes at most, so a value that short ends sessions in use |
| Life of a session of the mobile application | Bearer session | 365 days | `APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS` | `401` `unauthenticated`: the person signs in again |
| Life of a session of the mobile application without a request | Bearer session | 90 days | `APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS` | `401` `unauthenticated`: the person signs in again |
| Age of the proof of identity, for a sensitive change | Session | 10 minutes | `APP_REAUTHENTICATION_MAX_AGE_SECONDS` | `403` `reauthentication_required`: the person proves their identity again |
| Life of a sign-up link | Link | 24 hours | `APP_SIGN_UP_LINK_LIFETIME_SECONDS` | `400` `invalid_link`; the person asks for another |
| Life of a password reset link | Link | 30 minutes | `APP_RESET_LINK_LIFETIME_SECONDS` | `400` `invalid_link`; the person asks for another |
| Life of a re-authentication code | Code | 10 minutes | `APP_REAUTHENTICATION_CODE_LIFETIME_SECONDS` | `403` `incorrect_code`; the person asks for another |
| Life of an email change link | Link | 30 minutes | `APP_EMAIL_CHANGE_LINK_LIFETIME_SECONDS` | `400` `invalid_link`; the person asks for another |
| Time to come back from a provider | Sign-in, re-authentication or linking under way | 10 minutes | `EXCHANGE_LIFETIME` in `packages/auth/src/foundation_auth/oidc.py` | Back to the sign-in page, with an error |
| Time without any use | Account | 730 days | `INACTIVE_ACCOUNT_DELAY` in `backend/src/app/core/retention.py` | At the next daily run, an email warns the person, once; not the only owner of an organization that has other members, who is not deleted either |
| Time to come back after that warning | Account | 30 days | `INACTIVITY_WARNING_DELAY` in `backend/src/app/core/retention.py` | At the next daily run, the account is deleted, even if the warning could not be sent |

## Operators of the backoffice

| Limit | For whom | Default | Set by | When it is reached |
| --- | --- | --- | --- | --- |
| Life of an operator's invitation link | Invitation | 24 hours | `OPERATOR_INVITATION_LIFETIME` in `backend/src/app/platform/operators/invitations.py` | The link is refused |
| Time to finish enrolling, once the invitation is accepted | Operator | 30 minutes | `ENROLLMENT_LIFETIME` in `backend/src/app/platform/operators/enrollment.py` | The enrollment is refused, and starts again from the link |
| Time to give the second factor, once the password is accepted | Sign-in of an operator | 5 minutes | `PENDING_SIGN_IN_LIFETIME` in `backend/src/app/platform/operators/sign_in.py` | `401` `unauthenticated`: the operator starts again |
| Life of an operator's session | Session of an operator | 12 hours | `APP_OPERATOR_SESSION_ABSOLUTE_LIFETIME_SECONDS` | `401` `operator_session_required`: the operator signs in again. The setting can only shorten it |
| Life of an operator's session without a request | Session of an operator | 30 minutes | `APP_OPERATOR_SESSION_IDLE_LIFETIME_SECONDS` | `401` `operator_session_required`: the operator signs in again. The setting can only shorten it |
| Age of the second factor's proof, for a sensitive action | Session of an operator | 5 minutes | `FRESH_PROOF_LIFETIME` in `backend/src/app/platform/operators/fresh_proof.py` | `403` `step_up_required`: the operator gives a code again |
| Name of an operator of the backoffice | Operator, `operators create` | 100 characters | `MAX_DISPLAY_NAME_LENGTH` in `backend/src/app/platform/operators/invitations.py` | The command is refused, exit code 1 |

## Text lengths and page sizes

| Limit | For whom | Default | Set by | When it is reached |
| --- | --- | --- | --- | --- |
| Email | Every form that takes one | 254 bytes | `MAX_ADDRESS_BYTES` in `packages/auth/src/foundation_auth/emails.py` | `422` `validation_failed` on `email`; at sign-in, `401` `unauthenticated`, as for an unknown account, up to 320 characters and `422` above |
| Name of an organization | Organization | 100 characters | `MAX_NAME_LENGTH` in `backend/src/app/platform/organizations/routes.py` | `422` `validation_failed`; the page's field takes no more |
| Display name | Account | 100 characters | `MAX_DISPLAY_NAME_LENGTH` in `backend/src/app/platform/accounts/profile_routes.py` | `422` `validation_failed` on `display_name` |
| Title of an item | Item | 200 characters | `TITLE_MAX_LENGTH` in `backend/src/app/features/items/models.py` | `422` `validation_failed`; the page's field takes no more |
| Description of an item, through the API | Item | 5,000 characters | `DESCRIPTION_MAX_LENGTH` in `backend/src/app/features/items/models.py` | `422` `validation_failed` |
| Description of an item, in the page | Item | 2,000 characters | `DESCRIPTION_MAX_LENGTH` in `frontend/src/features/items/item-form.tsx` | The field takes no more |
| Name of a file | File | 255 characters | `DISPLAY_NAME_MAX_LENGTH` in `backend/src/app/platform/files/models.py` | `422` `validation_failed` on `name` |
| Page size, when none is asked | Every paginated list of the API | 50 entries | `DEFAULT_PAGE_SIZE` in `backend/src/app/core/pagination.py` | `next_cursor` leads to the next page |
| Page size, at most | Every paginated list of the API | 100 entries | `MAX_PAGE_SIZE` in `backend/src/app/core/pagination.py` | No error: a larger `limit` is brought down to it |
| Age of the events shown on the Activity page | Organization | 365 days | `RETENTION` in `backend/src/app/platform/organizations/activity_routes.py` | Older events are not shown |
| Jobs listed, when none is asked | Operator, `jobs list` | 50 jobs | `DEFAULT_LIST_LIMIT` in `backend/src/app/operations/cli.py` | The older jobs are not shown |
| Jobs listed, at most | Operator, `jobs list --limit` | 500 jobs | `MAX_LIST_LIMIT` in `backend/src/app/operations/cli.py` | The command is refused, exit code 2 |
| Shortest reason of an operation | Operator, `--reason` | 3 characters | `MIN_REASON_LENGTH` in `backend/src/app/core/operator.py` | The command is refused, exit code 1 |
| Longest reason of an operation | Operator, `--reason` | 500 characters | `MAX_REASON_LENGTH` in `backend/src/app/core/operator.py` | The command is refused, exit code 1 |

The name of an operator (`--operator`) has at most 64 characters; a longer one is refused with exit code 1.

## Exports and background jobs

| Limit | For whom | Default | Set by | When it is reached |
| --- | --- | --- | --- | --- |
| Size of a data export | Account | 1 GiB | `APP_EXPORT_MAX_SIZE_BYTES` | The export fails and is not retried; the Activity page says it could not be made, and the profile page too if it stayed open |
| Time to download a data export | Account | 7 days | `EXPORT_RETENTION` in `backend/src/app/core/retention.py` | `404` `not_found`; the person asks for a new one |
| Time before an unfinished export can be asked again | Account, one export at a time | 1 hour | `STALE_EXPORT` in `backend/src/app/platform/accounts/export_routes.py` | Before it, `409` `conflict`; after it, the unfinished export is given up and a new one starts, unless its job still waits for a worker |
| Time a repeated creation is recognized | Account, by `Idempotency-Key` | 24 hours | `IDEMPOTENCY_WINDOW` in `backend/src/app/core/retention.py` | No error: the key counts as new, and the request creates again |
| Retries of an email | Email | 4 retries | `RETRIES` in `backend/src/app/platform/email/tasks.py` | The email fails for good, and its content is erased when the failure is recorded ([operations.md](operations.md)); the person asks again, when the email answers a request |
| Size of an event a provider sends | Provider, `/api/webhooks/` | 262,144 bytes | `MAX_BODY_BYTES` in `backend/src/app/platform/webhooks/routes.py` | `413` `payload_too_large`, before its signature is checked |
| Retries of a data export | Account | 4 retries | `RETRIES` in `backend/src/app/workflows/data_export.py` | The export is given up; the person asks for a new one |
| Retries of an account deletion | Account | 6 retries | `RETRIES` in `backend/src/app/workflows/account_deletion.py` | The job fails and `account.deletion_failed` is recorded; the account stays blocked, and an hourly task queues the deletion again |
| Retries of the removal of the files of a deleted organization or account | Job | 4 retries | `OBJECT_REMOVAL_RETRIES` in `backend/src/app/platform/files/tasks.py` | The job fails and the objects stay in storage until an operator runs `jobs retry` |
| Time without a sign of life of a worker before its job is stalled | Job | 30 seconds | `STALLED_AFTER_SECONDS` in `backend/src/app/platform/tasks/operations.py` | Within a minute, the job is queued again, or ends as failed when its retries are used up (its task's own number, or the next line's) or when a newer job replaces it |
| Retries of a stalled job, for a task that declares none | Job | 3 retries | `DEFAULT_STALLED_RETRIES` in `backend/src/app/platform/tasks/operations.py` | The job ends as failed; `jobs list --failed` shows it |
