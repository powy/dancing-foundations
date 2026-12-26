"""The purges the retention registry declares, one periodic task per category (ADR-0079, point 3).

Each task deletes in batches, one short transaction per batch, and only what its condition allows:
a row still needed is never in the selection (an email still queued, an invitation that may still
be accepted, a session or a token that may still be used, a webhook event whose job can still
run). A run stops after `MAX_PURGE_BATCHES` batches and the next day's run goes on, so a run is bounded and a task that is interrupted loses
nothing. Expiry is checked when the data is read, whatever these tasks do: a purge that runs late
only keeps rows longer. Every task has a queueing lock, so no second run waits behind a pending one.

The two logs (`audit_events`, `auth_events`) are purged only through their database functions,
which delete nothing younger than their 12 months (ADR-0081); the application has no other way.

Importing this module registers the tasks on the queue's app: `api.py` imports it.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import load_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.retention import (
    EMAIL_OUTBOX_RETENTION_DAYS,
    EXPIRED_CREDENTIAL_RETENTION_DAYS,
    INVITATION_RETENTION_DAYS,
    OPERATOR_INVITATION_RETENTION_DAYS,
    OPERATOR_PENDING_SIGN_IN_RETENTION_DAYS,
    OPERATOR_SESSION_RETENTION_DAYS,
    WEBHOOK_EVENT_RETENTION_DAYS,
)
from app.platform.tasks.operations import MAX_PURGE_BATCHES, PURGE_BATCH_SIZE
from app.platform.tasks.queue import app

logger = logging.getLogger(__name__)

PURGE_EMAIL_OUTBOX = "platform.tasks.purge_email_outbox"
PURGE_INVITATIONS = "platform.tasks.purge_invitations"
PURGE_EXPIRED_SESSIONS = "platform.tasks.purge_expired_sessions"
PURGE_EXPIRED_AUTH_TOKENS = "platform.tasks.purge_expired_auth_tokens"
PURGE_AUTH_EVENTS = "platform.tasks.purge_auth_events"
PURGE_AUDIT_EVENTS = "platform.tasks.purge_audit_events"
PURGE_WEBHOOK_EVENTS = "platform.tasks.purge_webhook_events"
PURGE_STALE_DELIVERABILITY_MARKS = "platform.tasks.purge_stale_deliverability_marks"
PURGE_OPERATOR_SESSIONS = "platform.tasks.purge_operator_sessions"
PURGE_OPERATOR_INVITATIONS = "platform.tasks.purge_operator_invitations"
PURGE_OPERATOR_PENDING_SIGN_INS = "platform.tasks.purge_operator_pending_sign_ins"

# Daily, at quiet hours, a few minutes apart and off the hour so projects do not all start at once.
PURGE_EMAIL_OUTBOX_CRON = "7 2 * * *"
PURGE_INVITATIONS_CRON = "17 2 * * *"
PURGE_EXPIRED_SESSIONS_CRON = "27 2 * * *"
PURGE_EXPIRED_AUTH_TOKENS_CRON = "37 2 * * *"
PURGE_AUTH_EVENTS_CRON = "47 2 * * *"
PURGE_AUDIT_EVENTS_CRON = "57 2 * * *"
PURGE_WEBHOOK_EVENTS_CRON = "7 3 * * *"
PURGE_STALE_DELIVERABILITY_MARKS_CRON = "27 3 * * *"
PURGE_OPERATOR_SESSIONS_CRON = "7 4 * * *"
PURGE_OPERATOR_INVITATIONS_CRON = "17 4 * * *"
PURGE_OPERATOR_PENDING_SIGN_INS_CRON = "37 4 * * *"

# Through a database function: the application role cannot delete from the outbox, and the function
# deletes only the rows sent or failed (a queued email still has to leave), ADR-0081.
PURGE_EMAIL_OUTBOX_CALL = text("SELECT purge_email_outbox(:size, :days)")

# The delay starts at the first of the expiry, the acceptance and the revocation; an invitation
# is accepted or revoked, never both, and an open one that has not expired is not in the selection.
INVITATION_END = (
    "least(expires_at, coalesce(accepted_at, expires_at), coalesce(revoked_at, expires_at))"
)
INVITATIONS_DOOMED = text(
    "DELETE FROM invitations WHERE id IN ("  # noqa: S608 - a constant expression, no input
    f"SELECT id FROM invitations WHERE {INVITATION_END}"
    " < clock_timestamp() - make_interval(days => :days)"
    f" ORDER BY {INVITATION_END} LIMIT :size FOR UPDATE SKIP LOCKED)"
)

# The delay starts at the first of the absolute expiry, the idle expiry (last use plus the idle
# delay of the session's transport, a setting) and the revocation.
IDLE_DELAY_OF_TRANSPORT = (
    "CASE transport WHEN 'bearer' THEN CAST(:bearer_idle_seconds AS double precision)"
    " ELSE CAST(:cookie_idle_seconds AS double precision) END"
)
SESSION_END = (
    f"least(expires_at, last_seen_at + make_interval(secs => {IDLE_DELAY_OF_TRANSPORT}),"
    " coalesce(revoked_at, expires_at))"
)
SESSIONS_DOOMED = text(
    "DELETE FROM sessions WHERE id IN ("  # noqa: S608 - a constant expression, no input
    f"SELECT id FROM sessions WHERE {SESSION_END}"
    " < clock_timestamp() - make_interval(days => :days)"
    f" ORDER BY {SESSION_END} LIMIT :size)"
)

# The delay starts at the expiry or the consumption, whichever comes first.
EXPIRY_OR_CONSUMPTION = "least(expires_at, coalesce(consumed_at, expires_at))"
AUTH_TOKENS_DOOMED = text(
    "DELETE FROM auth_tokens WHERE id IN ("  # noqa: S608 - a constant expression, no input
    f"SELECT id FROM auth_tokens WHERE {EXPIRY_OR_CONSUMPTION}"
    " < clock_timestamp() - make_interval(days => :days)"
    f" ORDER BY {EXPIRY_OR_CONSUMPTION} LIMIT :size)"
)

# The delay starts at the reception. An event is done with once processed, or once no job can still
# process it: its job failed for good, was canceled or aborted, or is gone. The final statuses are
# the ones listed, so a status this code does not know keeps the event.
WEBHOOK_EVENTS_DOOMED = text(
    "DELETE FROM webhook_events WHERE id IN ("
    "SELECT event.id FROM webhook_events AS event"
    " WHERE event.received_at < clock_timestamp() - make_interval(days => :days)"
    " AND (event.processed_at IS NOT NULL OR NOT EXISTS ("
    "SELECT FROM procrastinate_jobs AS job"
    " WHERE job.task_name = 'platform.webhooks.process_event'"
    " AND job.args->>'event_id' = CAST(event.id AS text)"
    " AND job.status NOT IN ('succeeded', 'failed', 'cancelled', 'aborted')))"
    " ORDER BY event.received_at LIMIT :size)"
)

# The addresses are compared again by the outer statement: a mark rewritten for the account's
# current address after the selection stays.
STALE_MARKS_DOOMED = text(
    "DELETE FROM email_deliverability AS mark USING accounts"
    " WHERE accounts.id = mark.account_id AND accounts.email IS DISTINCT FROM mark.address"
    " AND mark.account_id IN (SELECT stale.account_id FROM email_deliverability AS stale"
    " JOIN accounts AS owner ON owner.id = stale.account_id"
    " WHERE owner.email IS DISTINCT FROM stale.address LIMIT :size)"
)

OPERATOR_SESSIONS_DOOMED = text(
    "DELETE FROM operator_sessions WHERE id IN ("
    "SELECT id FROM operator_sessions"
    " WHERE expires_at < clock_timestamp() - make_interval(days => :days)"
    " ORDER BY expires_at LIMIT :size)"
)

OPERATOR_PENDING_SIGN_INS_DOOMED = text(
    "DELETE FROM operator_pending_sign_ins WHERE id IN ("
    "SELECT id FROM operator_pending_sign_ins"
    " WHERE expires_at < clock_timestamp() - make_interval(days => :days)"
    " ORDER BY expires_at LIMIT :size)"
)

# As for an organization's invitation; no row is locked first, which would need the right to update.
OPERATOR_INVITATIONS_DOOMED = text(
    "DELETE FROM operator_invitations WHERE id IN ("  # noqa: S608 - a constant expression, no input
    f"SELECT id FROM operator_invitations WHERE {INVITATION_END}"
    " < clock_timestamp() - make_interval(days => :days)"
    f" ORDER BY {INVITATION_END} LIMIT :size)"
)

PURGE_AUTH_EVENTS_CALL = text("SELECT purge_auth_events(:size)")
PURGE_AUDIT_EVENTS_CALL = text("SELECT purge_audit_events(:size)")


async def purge_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    statement: TextClause,
    parameters: Mapping[str, Any] | None = None,
    *,
    function_returns_count: bool = False,
) -> int:
    """Run `statement` batch after batch, one short transaction each, until a batch is not full.

    The statement deletes at most `:size` rows and reports how many: its row count, or the count
    a purge function returns as its one value.
    """
    total = 0
    for _ in range(MAX_PURGE_BATCHES):
        async with session_factory() as session, session.begin():
            result = await session.execute(
                statement, {**(parameters or {}), "size": PURGE_BATCH_SIZE}
            )
            removed = (
                int(result.scalar_one()) if function_returns_count else int(result.rowcount)  # type: ignore[attr-defined]
            )
        total += removed
        if removed < PURGE_BATCH_SIZE:
            break
    return total


async def purge_email_outbox_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    days: int = EMAIL_OUTBOX_RETENTION_DAYS,
) -> int:
    """Remove the emails sent or failed more than `days` ago; a queued one is never removed."""
    return await purge_in_batches(
        session_factory, PURGE_EMAIL_OUTBOX_CALL, {"days": days}, function_returns_count=True
    )


async def purge_invitations_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    days: int = INVITATION_RETENTION_DAYS,
) -> int:
    """Remove the invitations expired, accepted or revoked more than `days` ago."""
    return await purge_in_batches(session_factory, INVITATIONS_DOOMED, {"days": days})


async def purge_expired_sessions_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    cookie_idle_seconds: int,
    bearer_idle_seconds: int,
    days: int = EXPIRED_CREDENTIAL_RETENTION_DAYS,
) -> int:
    """Remove the sessions expired or revoked more than `days` ago; a usable one is never removed."""
    return await purge_in_batches(
        session_factory,
        SESSIONS_DOOMED,
        {
            "days": days,
            "cookie_idle_seconds": cookie_idle_seconds,
            "bearer_idle_seconds": bearer_idle_seconds,
        },
    )


async def purge_expired_auth_tokens_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    days: int = EXPIRED_CREDENTIAL_RETENTION_DAYS,
) -> int:
    """Remove the tokens expired or consumed more than `days` ago; a pending one is never removed."""
    return await purge_in_batches(session_factory, AUTH_TOKENS_DOOMED, {"days": days})


async def purge_auth_events_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Remove the authentication log lines older than 12 months, through the database function."""
    return await purge_in_batches(
        session_factory, PURGE_AUTH_EVENTS_CALL, function_returns_count=True
    )


async def purge_audit_events_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Remove the audit log lines older than 12 months, through the database function."""
    return await purge_in_batches(
        session_factory, PURGE_AUDIT_EVENTS_CALL, function_returns_count=True
    )


async def purge_webhook_events_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    days: int = WEBHOOK_EVENT_RETENTION_DAYS,
) -> int:
    """Remove the events received more than `days` ago; one whose job can still run is kept."""
    return await purge_in_batches(session_factory, WEBHOOK_EVENTS_DOOMED, {"days": days})


async def purge_stale_deliverability_marks_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Remove the undeliverable marks that name an address their account no longer has."""
    return await purge_in_batches(session_factory, STALE_MARKS_DOOMED)


async def purge_operator_sessions_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    days: int = OPERATOR_SESSION_RETENTION_DAYS,
) -> int:
    """Remove the operators' sessions expired more than `days` ago; one that ends is deleted then."""
    return await purge_in_batches(session_factory, OPERATOR_SESSIONS_DOOMED, {"days": days})


async def purge_operator_invitations_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    days: int = OPERATOR_INVITATION_RETENTION_DAYS,
) -> int:
    """Remove the operators' invitations expired, accepted or revoked more than `days` ago."""
    return await purge_in_batches(session_factory, OPERATOR_INVITATIONS_DOOMED, {"days": days})


async def purge_operator_pending_sign_ins_in_batches(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    days: int = OPERATOR_PENDING_SIGN_IN_RETENTION_DAYS,
) -> int:
    """Remove the operators' sign-ins left without a second factor, expired `days` ago or more."""
    return await purge_in_batches(session_factory, OPERATOR_PENDING_SIGN_INS_DOOMED, {"days": days})


def register_purge(
    name: str,
    cron: str,
    purge: Callable[[async_sessionmaker[AsyncSession]], Awaitable[int]],
    what: str,
) -> None:
    """Declare the periodic task `name`: it opens its own pool, purges, closes it and logs a count."""

    async def run(timestamp: int) -> None:
        engine = create_database_engine(load_settings())
        try:
            removed = await purge(create_session_factory(engine))
        finally:
            await engine.dispose()
        logger.info("purged %d %s", removed, what)

    run.__name__ = name.rsplit(".", maxsplit=1)[-1]
    app.periodic(cron=cron)(app.task(name=name, queueing_lock=name)(run))


async def _purge_expired_sessions(session_factory: async_sessionmaker[AsyncSession]) -> int:
    settings = load_settings()
    return await purge_expired_sessions_in_batches(
        session_factory,
        cookie_idle_seconds=settings.session_idle_lifetime_seconds,
        bearer_idle_seconds=settings.bearer_session_idle_lifetime_seconds,
    )


register_purge(
    PURGE_EMAIL_OUTBOX,
    PURGE_EMAIL_OUTBOX_CRON,
    purge_email_outbox_in_batches,
    "emails of the outbox",
)
register_purge(
    PURGE_INVITATIONS, PURGE_INVITATIONS_CRON, purge_invitations_in_batches, "invitations"
)
register_purge(
    PURGE_EXPIRED_SESSIONS, PURGE_EXPIRED_SESSIONS_CRON, _purge_expired_sessions, "expired sessions"
)
register_purge(
    PURGE_EXPIRED_AUTH_TOKENS,
    PURGE_EXPIRED_AUTH_TOKENS_CRON,
    purge_expired_auth_tokens_in_batches,
    "expired authentication tokens",
)
register_purge(
    PURGE_AUTH_EVENTS, PURGE_AUTH_EVENTS_CRON, purge_auth_events_in_batches, "authentication events"
)
register_purge(
    PURGE_AUDIT_EVENTS, PURGE_AUDIT_EVENTS_CRON, purge_audit_events_in_batches, "audit events"
)
register_purge(
    PURGE_WEBHOOK_EVENTS,
    PURGE_WEBHOOK_EVENTS_CRON,
    purge_webhook_events_in_batches,
    "webhook events",
)
register_purge(
    PURGE_STALE_DELIVERABILITY_MARKS,
    PURGE_STALE_DELIVERABILITY_MARKS_CRON,
    purge_stale_deliverability_marks_in_batches,
    "undeliverable marks of former addresses",
)
register_purge(
    PURGE_OPERATOR_SESSIONS,
    PURGE_OPERATOR_SESSIONS_CRON,
    purge_operator_sessions_in_batches,
    "operator sessions",
)
register_purge(
    PURGE_OPERATOR_INVITATIONS,
    PURGE_OPERATOR_INVITATIONS_CRON,
    purge_operator_invitations_in_batches,
    "operator invitations",
)
register_purge(
    PURGE_OPERATOR_PENDING_SIGN_INS,
    PURGE_OPERATOR_PENDING_SIGN_INS_CRON,
    purge_operator_pending_sign_ins_in_batches,
    "pending operator sign-ins",
)
