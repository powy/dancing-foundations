"""The retention registry: how long each table keeps its rows, or why it keeps them for good.

ADR-0079 asks that every table of the schema be declared, either with a delay and the
condition that allows its purge, or as permanent with its lifecycle stated. A test lists the
tables of the migrated database and fails on one that is not here, and on an entry that names
no table. A change that adds a table adds its entry in the same commit.

This module only describes. The purge of each category is a batch task of its own, and expiry
is checked when the data is read, whatever the purge does (ADR-0079, point 2).
"""

import datetime as dt
from dataclasses import dataclass

# The default delay of finished jobs (ADR-0079): a project that keeps them longer changes it here.
FINISHED_JOBS_RETENTION_DAYS = 30
# What an email was, to whom, when and with what result (its content is cleared at sending): ADR-0041.
EMAIL_OUTBOX_RETENTION_DAYS = 30
# The raw content of a received webhook event, kept to debug and replay a processing step; it can
# hold an address, so the privacy policy states this delay (ADR-0066 rule 7, C06).
WEBHOOK_EVENT_RETENTION_DAYS = 30
# The window an idempotency key protects a request, and how long its row lives: the API promises
# 24 hours, so a project may lengthen it but never shorten it (ADR-0068, ADR-0079).
IDEMPOTENCY_WINDOW = dt.timedelta(hours=24)
# How long an upload may stay `pending` before the cleanup marks it for deletion (ADR-0059): an
# upload that finishes after this finds its row gone and removes what it wrote.
PENDING_UPLOAD_DELAY = dt.timedelta(hours=24)
# How long a `ready` file sent for a use that links it to something (an item's attachment) may
# stay unlinked before the cleanup marks it for deletion (ADR-0059): time enough to attach it.
UNATTACHED_FILE_DELAY = dt.timedelta(hours=24)
# How long a data export stays downloadable (C08): the download is refused after it, whatever the
# purge does (ADR-0079); the purge marks the file `deleting` to reclaim the space.
EXPORT_RETENTION = dt.timedelta(days=7)
# An object with no row is not counted as an orphan before it is this old: an upload in progress
# has its row, but the reconciliation reads the storage and the table at two instants (ADR-0059).
ORPHAN_OBJECT_GRACE = dt.timedelta(hours=24)
# How long an expired or revoked session and an expired or consumed token are kept before the purge
# removes them: expiry is checked when they are read, so this only limits retention (ADR-0079).
EXPIRED_CREDENTIAL_RETENTION_DAYS = 7
# How long an invitation that expired, was accepted or was revoked is kept (C11); its history stays
# in the audit log.
INVITATION_RETENTION_DAYS = 30
# How long an operator's invitation is kept once it ended, and an operator's session once it
# expired (ADR-0116, rule 1): a session goes with the first daily purge a day after its expiry.
OPERATOR_INVITATION_RETENTION_DAYS = 7
OPERATOR_SESSION_RETENTION_DAYS = 1
# A sign-in left without its second factor is refused after five minutes (ADR-0116, rule 8).
OPERATOR_PENDING_SIGN_IN_RETENTION_DAYS = 1
# An account with no sign-in and no use for this long is warned, then deleted `INACTIVITY_WARNING_DELAY`
# later if it still shows none (C08, ADR-0079). Two years is the CNIL's recommendation for customer
# accounts, not a legal limit; a project that wants another delay changes it here.
INACTIVE_ACCOUNT_DELAY = dt.timedelta(days=730)
INACTIVITY_WARNING_DELAY = dt.timedelta(days=30)


@dataclass(frozen=True)
class Delay:
    """Rows are purged `days` after `starts_at`, only when `purge_condition` holds."""

    days: int
    starts_at: str
    purge_condition: str
    origin: str


@dataclass(frozen=True)
class Permanent:
    """Rows are kept for the stated lifecycle, which is not a delay."""

    lifecycle: str
    origin: str


Retention = Delay | Permanent

_QUEUE_ROWS_FOLLOW_THEIR_JOB = Permanent(
    lifecycle="Deleted with the finished job they describe, after its delay",
    origin="ADR-0053, ADR-0079",
)

# Every table of the schemas the project manages, by name.
RETENTION_REGISTRY: dict[str, Retention] = {
    "alembic_version": Permanent(
        lifecycle="One row per series, for the life of the database: the migrations' own record",
        origin="ADR-0011",
    ),
    "project_identity": Permanent(
        lifecycle="One row, for the life of the database: the name the start-up check reads",
        origin="ADR-0080",
    ),
    "email_outbox": Delay(
        days=EMAIL_OUTBOX_RETENTION_DAYS,
        starts_at="End of sending (sent or failed)",
        purge_condition=(
            "The row is sent or failed; a queued row is never purged "
            "(`platform.tasks.purge_email_outbox`)"
        ),
        origin="ADR-0041, ADR-0079",
    ),
    "email_deliverability": Permanent(
        lifecycle=(
            "One row per account, kept while the account lives: it names an address, and counts "
            "only while the account's address is still that one; a mark of a former address is "
            "ignored when read and removed by `platform.tasks.purge_stale_deliverability_marks`; "
            "deleted by the application in the last step of the account's deletion "
            "(`platform.accounts.delete_account`)"
        ),
        origin="ADR-0041, ADR-0066, ADR-0079, C08",
    ),
    "webhook_events": Delay(
        days=WEBHOOK_EVENT_RETENTION_DAYS,
        starts_at="Reception of the event",
        purge_condition=(
            "The event is processed, or no job can still process it (failed for good, which the "
            "diagnostics report and the log names, canceled, aborted or removed); one whose job "
            "can still run is never purged (`platform.tasks.purge_webhook_events`)"
        ),
        origin="ADR-0066, ADR-0079",
    ),
    "accounts": Permanent(
        lifecycle=(
            "Kept for good: a deleted account is anonymized, not removed, so references to it "
            "stay valid; an inactive one is warned 2 years after its last use (`INACTIVE_ACCOUNT_DELAY`) and "
            "deleted 30 days after the warning (`INACTIVITY_WARNING_DELAY`) as on request, by the tasks "
            "`platform.accounts.warn_inactive_accounts` and `platform.accounts.delete_inactive_accounts`; "
            "never the only owner of an organization that has other members"
        ),
        origin="ADR-0072, ADR-0079, C08",
    ),
    "terms_acceptances": Permanent(
        lifecycle=(
            "Kept while the account lives, as the history the data export lists; deleted by the "
            "application in the last step of the account's deletion, with its profile and its "
            "settings (`platform.accounts.delete_account`)"
        ),
        origin="C08, C09, ADR-0072",
    ),
    "profiles": Permanent(
        lifecycle=(
            "Kept while the account lives; deleted by the application in the last step of the "
            "account's deletion, with its settings and its terms acceptances "
            '(`platform.accounts.delete_account`); the interface then shows "Deleted account"'
        ),
        origin="ADR-0072, C08",
    ),
    "account_settings": Permanent(
        lifecycle=(
            "Kept while the account lives; deleted by the application in the last step of the "
            "account's deletion, with its profile (`platform.accounts.delete_account`)"
        ),
        origin="ADR-0016, C04, C08",
    ),
    "organizations": Permanent(
        lifecycle=(
            "Kept while it has a member; a team one is deleted by an owner, or by its last member "
            "leaving, with its memberships and invitations, in one transaction (C11); the personal "
            "one, and a team one the account "
            "alone belongs to, go in the account's deletion, each in its own transaction "
            "(`platform.accounts.delete_account`)"
        ),
        origin="ADR-0044, ADR-0054, C08, C11",
    ),
    "files": Permanent(
        lifecycle=(
            "A `pending` row that never became `ready` is marked `deleting` after 24 hours "
            "(`PENDING_UPLOAD_DELAY`, the cleanup task `platform.files.cleanup_stale_uploads`); a "
            "`ready` one that its use never linked to anything is marked `deleting` after 24 hours "
            "(`UNATTACHED_FILE_DELAY`, the same cleanup task); a "
            "linked one is kept until it is deleted, which marks it `deleting`; the task "
            "`platform.files.delete_marked_files` removes the object, then the row. The "
            "reconciliation counts the objects with no row and older than `ORPHAN_OBJECT_GRACE` "
            "and deletes nothing. An organization's deletion removes its rows and queues "
            "`platform.files.delete_organization_objects`, which removes everything stored under "
            "it; a data export (purpose `export`) expires 7 days after its generation "
            "(`EXPORT_RETENTION`): the download is refused from then, and the task "
            "`platform.files.expire_exports` marks it `deleting`; an account's deletion deletes its own files' rows and queues "
            "`platform.files.delete_account_objects`, which removes everything stored under "
            "`account/{id}/`, and its personal organization's deletion does the rest"
        ),
        origin="ADR-0055, ADR-0059, ADR-0079, C08, C11",
    ),
    "items": Permanent(
        lifecycle=(
            "Kept until a member deletes it, or until its organization is deleted, which deletes "
            "its items first (C03, C11); an account's deletion keeps the items it created, whose "
            "author stays valid as an anonymized account"
        ),
        origin="ADR-0044, C03, C08, C11",
    ),
    "item_attachments": Permanent(
        lifecycle=(
            "Kept until a member detaches the file or deletes the item, which deletes the link "
            "and marks the file `deleting` in the same transaction (the files' own lifecycle "
            "then applies); an organization's deletion deletes the links first, then the items "
            "and the files (C03, C11)"
        ),
        origin="ADR-0044, ADR-0055, C03, C11",
    ),
    "idempotency_keys": Delay(
        days=1,
        starts_at="First request",
        purge_condition="The key is complete; a key still in progress is never purged",
        origin="ADR-0068, ADR-0079",
    ),
    "invitations": Delay(
        days=INVITATION_RETENTION_DAYS,
        starts_at="Expiry, acceptance or revocation, whichever comes first",
        purge_condition=(
            "The invitation is expired, accepted or revoked; an open one that has not expired is "
            "never purged, but it goes with its organization's deletion (C11) and is revoked when "
            "the account that sent it is deleted (`platform.accounts.delete_account`); "
            "the task is `platform.tasks.purge_invitations`"
        ),
        origin="ADR-0079, C11",
    ),
    "memberships": Permanent(
        lifecycle=(
            "Kept while the member belongs to the organization; deleted when the member leaves or is "
            "removed (C11), with its organization's deletion, or when the account is deleted, which "
            "takes it out of each organization it belongs to (`platform.accounts.delete_account`)"
        ),
        origin="ADR-0044, C08, C11",
    ),
    "sign_in_methods": Permanent(
        lifecycle="Kept while the account lives; removed by the account's owner or its deletion",
        origin="ADR-0017, ADR-0072",
    ),
    "credentials": Permanent(
        lifecycle="Deleted with its sign-in method, whenever that is removed",
        origin="ADR-0017, ADR-0072",
    ),
    "auth_factors": Permanent(
        lifecycle="Kept while the account lives; removed by the account's owner or its deletion",
        origin="ADR-0017, ADR-0072",
    ),
    "sessions": Delay(
        days=EXPIRED_CREDENTIAL_RETENTION_DAYS,
        starts_at="Expiry (absolute, or idle: last use plus the idle delay of its transport) or revocation, whichever comes first",
        purge_condition=(
            "The session is expired or revoked; a live session is never purged "
            "(`platform.tasks.purge_expired_sessions`)"
        ),
        origin="ADR-0018, ADR-0079",
    ),
    "auth_tokens": Delay(
        days=EXPIRED_CREDENTIAL_RETENTION_DAYS,
        starts_at="Expiry or consumption, whichever comes first",
        purge_condition=(
            "The token is expired or consumed; a pending one is never purged "
            "(`platform.tasks.purge_expired_auth_tokens`)"
        ),
        origin="ADR-0017, ADR-0079",
    ),
    "auth_events": Delay(
        days=365,  # the function counts 12 calendar months
        starts_at="Recording date",
        purge_condition=(
            "Only through purge_auth_events, which fixes the 12 months itself "
            "(`platform.tasks.purge_auth_events`)"
        ),
        origin="ADR-0072, ADR-0079, ADR-0081",
    ),
    "audit_events": Delay(
        days=365,  # the function counts 12 calendar months
        starts_at="Recording date",
        purge_condition=(
            "Only through purge_audit_events, which fixes the 12 months itself "
            "(`platform.tasks.purge_audit_events`)"
        ),
        origin="ADR-0077, ADR-0079, ADR-0081",
    ),
    "rate_limit_counters": Delay(
        days=1,
        starts_at="End of the counter's window",
        purge_condition=(
            "Only through purge_rate_limit_counters, which fixes the 24 hours itself; "
            "never a window still running"
        ),
        origin="ADR-0079, ADR-0085",
    ),
    "oidc_exchanges": Delay(
        days=1,
        starts_at="Expiry of the exchange (10 minutes after it starts)",
        purge_condition=(
            "The exchange is expired, used or not; a return finds nothing once it has expired, "
            "whatever the purge does"
        ),
        origin="ADR-0017, ADR-0079",
    ),
    "operators": Permanent(
        lifecycle=(
            "Kept while the operator has access; a suspended operator's row is kept 12 months from "
            "`suspended_at`, since the audit log refers to it, then anonymized (nothing suspends "
            "an operator yet: the anonymization is built with the suspension). An invited operator "
            "who never accepts keeps the row too: nothing removes it yet (BKO-Q23)"
        ),
        origin="ADR-0116, ADR-0079",
    ),
    "operator_credentials": Permanent(
        lifecycle="Kept while the operator has access; deleted when the access is reset",
        origin="ADR-0116",
    ),
    "operator_factors": Permanent(
        lifecycle="Kept until the operator removes the factor or the access is reset",
        origin="ADR-0116",
    ),
    "operator_sessions": Delay(
        days=OPERATOR_SESSION_RETENTION_DAYS,
        starts_at="Absolute expiry, 12 hours at most after the sign-in",
        purge_condition=(
            "The session is past its absolute expiry; one that ends before is deleted at once "
            "(`platform.tasks.purge_operator_sessions`)"
        ),
        origin="ADR-0116, ADR-0079",
    ),
    "operator_pending_sign_ins": Delay(
        days=OPERATOR_PENDING_SIGN_IN_RETENTION_DAYS,
        starts_at="Expiry, five minutes after the password was accepted",
        purge_condition=(
            "The sign-in is expired; one that ends with its second factor is deleted then "
            "(`platform.tasks.purge_operator_pending_sign_ins`)"
        ),
        origin="ADR-0116, ADR-0079",
    ),
    "operator_invitations": Delay(
        days=OPERATOR_INVITATION_RETENTION_DAYS,
        starts_at="Expiry, acceptance or revocation, whichever comes first",
        purge_condition=(
            "The invitation is expired, accepted or revoked; an open one that has not expired is "
            "never purged (`platform.tasks.purge_operator_invitations`)"
        ),
        origin="ADR-0116, ADR-0079",
    ),
    "procrastinate_jobs": Delay(
        days=FINISHED_JOBS_RETENTION_DAYS,
        starts_at="End of execution",
        purge_condition=(
            "Succeeded, canceled, aborted, or failed after the last attempt; "
            "never a job still waiting, running or retryable"
        ),
        origin="ADR-0053, ADR-0079",
    ),
    "procrastinate_events": _QUEUE_ROWS_FOLLOW_THEIR_JOB,
    "procrastinate_periodic_defers": Permanent(
        lifecycle="The last tick of each periodic task: the library deletes the older ones itself",
        origin="ADR-0053",
    ),
    "procrastinate_workers": Permanent(
        lifecycle="One row per running worker; a starting worker removes those whose heartbeat stopped",
        origin="ADR-0080",
    ),
}


def undeclared_tables(present: set[str]) -> set[str]:
    """Return the tables that exist in the database and have no entry."""
    return present - RETENTION_REGISTRY.keys()


def unknown_entries(present: set[str]) -> set[str]:
    """Return the entries that name no table of the database."""
    return RETENTION_REGISTRY.keys() - present
