"""Warn the inactive accounts, then delete them as if their person had asked (C08, ADR-0079).

Two periodic tasks, each idempotent and bounded. The package records the date of an account's last
activity (`foundation_auth.activity`); an account with none for `INACTIVE_ACCOUNT_DELAY` gets one
email and its warning date. When `INACTIVITY_WARNING_DELAY` has passed since then, and the account
still shows no activity, it is blocked and its deletion is queued exactly as the route does
(`platform.accounts.deletion_routes`), so the task of `account_deletion.py` finishes it. A sign-in
or a day's use of a session empties the warning, which cancels the deletion.

An account that is the only owner of an organization with other members is never warned nor
deleted this way: another member must be made owner first (C11), as for a deletion on request.
Each account is handled in its own transaction, after its conditions are checked again, so a
person who signs in meanwhile is left alone. A failure is raised, the run stops, and the next
day's run goes on from the start: nothing was recorded for the account that failed.
"""

import datetime as dt
import logging
import uuid
from dataclasses import dataclass

from foundation_auth.inactivity import (
    InactiveAccount,
    NotDueForDeletion,
    accounts_to_delete,
    accounts_to_warn,
    block_inactive_account,
    mark_inactivity_warned,
    start_activity_measure,
)
from foundation_auth.sign_in import Occasion
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.clock import utc_now
from app.core.config import Settings, load_settings
from app.core.database import create_database_engine
from app.core.identifiers import new_identifier
from app.core.request_id import current_request_id
from app.core.retention import INACTIVE_ACCOUNT_DELAY, INACTIVITY_WARNING_DELAY
from app.core.unit_of_work import unit_of_work
from app.platform.accounts.api import (
    DELETE_ACCOUNT,
    DeleteAccountArguments,
    EmailContext,
    InactivityWarningEmail,
    queue_inactivity_warning,
    read_settings,
)
from app.platform.audit.api import (
    ACCOUNT_DELETION_REQUESTED,
    Actor,
    NoDetails,
    Target,
    record_event,
)
from app.platform.organizations.api import (
    organizations_left_without_owner,
    revoke_invitations_sent_by,
)
from app.platform.tasks.api import TaskDefinition, TaskRun, enqueue, register_task

logger = logging.getLogger(__name__)

WARN_INACTIVE_ACCOUNTS = "platform.accounts.warn_inactive_accounts"
DELETE_INACTIVE_ACCOUNTS = "platform.accounts.delete_inactive_accounts"

# Daily, at a quiet hour, off the hour; the warning runs before the deletion.
WARN_CRON = "13 5 * * *"
DELETE_CRON = "43 5 * * *"
# Accounts read per batch, and batches per run: a run is bounded and the next day's goes on.
BATCH_SIZE = 100
MAX_BATCHES = 50


class TickArguments(BaseModel):
    """A periodic call passes only the tick's time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp: int


@dataclass(frozen=True)
class Counts:
    """What a run did, for the log: numbers only."""

    done: int
    skipped: int


async def warn_inactive_accounts(_: TickArguments, __: TaskRun) -> None:
    """Warn every account inactive for `INACTIVE_ACCOUNT_DELAY` that was not warned yet."""
    settings = load_settings()
    if settings.public_url is None:
        # The link of the email needs it; nothing is recorded, so the next run tries again.
        logger.error("the warning of inactive accounts needs APP_PUBLIC_URL: none was sent")
        return
    engine = create_database_engine(settings)
    try:
        counts = await run_warnings(engine, settings, utc_now())
    finally:
        await engine.dispose()
    logger.info("inactive accounts: %d warned, %d skipped", counts.done, counts.skipped)


async def delete_inactive_accounts(_: TickArguments, __: TaskRun) -> None:
    """Block, and queue the deletion of, every account warned long enough ago and still inactive."""
    settings = load_settings()
    if settings.public_url is None:
        # The confirmation of the deletion needs it: block nobody the task could not finish.
        logger.error("the deletion of inactive accounts needs APP_PUBLIC_URL: none was queued")
        return
    engine = create_database_engine(settings)
    try:
        counts = await run_deletions(engine, settings, utc_now())
    finally:
        await engine.dispose()
    logger.info("inactive accounts: %d deletions queued, %d skipped", counts.done, counts.skipped)


async def run_warnings(engine: AsyncEngine, settings: Settings, now: dt.datetime) -> Counts:
    """One run of the warning task; separate from the task so a test can give it the time."""
    context = EmailContext(
        public_url=str(settings.public_url),
        application=settings.application_name,
        link_lifetime_seconds=0,
    )
    await _start_the_measure(engine, now)
    warned = skipped = 0
    after: uuid.UUID | None = None
    for _ in range(MAX_BATCHES):
        async with unit_of_work(engine) as session:
            batch = await accounts_to_warn(session, now, INACTIVE_ACCOUNT_DELAY, BATCH_SIZE, after)
        if not batch:
            break
        for candidate in batch:
            if await _warn(engine, settings, context, candidate, now):
                warned += 1
            else:
                skipped += 1
        after = batch[-1].account_id
    return Counts(warned, skipped)


async def _start_the_measure(engine: AsyncEngine, now: dt.datetime) -> None:
    """Date the accounts nothing measured yet, a batch per transaction: their delay starts now."""
    for _ in range(MAX_BATCHES):
        async with unit_of_work(engine) as session:
            changed = await start_activity_measure(session, now, BATCH_SIZE)
        if changed < BATCH_SIZE:
            break


async def _warn(
    engine: AsyncEngine,
    settings: Settings,
    context: EmailContext,
    candidate: InactiveAccount,
    now: dt.datetime,
) -> bool:
    """Warn one account in its own transaction; `False` when it is not to be warned any more."""
    async with unit_of_work(engine) as session:
        if await organizations_left_without_owner(session, candidate.account_id):
            return False
        warned = await mark_inactivity_warned(
            session, candidate.account_id, now, INACTIVE_ACCOUNT_DELAY
        )
        if warned is None:
            return False
        language = await _language_of(session, settings, candidate.account_id)
        deletion_date = (now + INACTIVITY_WARNING_DELAY).astimezone(dt.UTC).date()
        await queue_inactivity_warning(
            session, InactivityWarningEmail(warned.email, language, deletion_date), context
        )
    return True


async def _language_of(session: AsyncSession, settings: Settings, account_id: uuid.UUID) -> str:
    """The language the person chose in their settings, or the first the application offers."""
    stored = (await read_settings(session, account_id)).document.get("language")
    if isinstance(stored, str) and stored in settings.enabled_locales:
        return stored
    return settings.enabled_locales[0]


async def run_deletions(engine: AsyncEngine, settings: Settings, now: dt.datetime) -> Counts:
    """One run of the deletion task; separate from the task so a test can give it the time."""
    queued = skipped = 0
    after: uuid.UUID | None = None
    for _ in range(MAX_BATCHES):
        async with unit_of_work(engine) as session:
            batch = await accounts_to_delete(
                session, now, INACTIVITY_WARNING_DELAY, BATCH_SIZE, after
            )
        if not batch:
            break
        for candidate in batch:
            if await _request_deletion(engine, settings, candidate, now):
                queued += 1
            else:
                skipped += 1
        after = batch[-1].account_id
    return Counts(queued, skipped)


async def _request_deletion(
    engine: AsyncEngine, settings: Settings, candidate: InactiveAccount, now: dt.datetime
) -> bool:
    """Block one account and queue its deletion in one transaction, like the route does."""
    account_id = candidate.account_id
    operation_id = new_identifier()
    async with unit_of_work(engine) as session:
        # Locked and counted before any write: a decision is taken before the first one.
        if await organizations_left_without_owner(session, account_id):
            return False
        blocked = await block_inactive_account(
            session,
            account_id,
            now,
            INACTIVITY_WARNING_DELAY,
            Occasion(now, current_request_id.get()),
        )
        if isinstance(blocked, NotDueForDeletion):
            return False
        language = await _language_of(session, settings, account_id)
        await revoke_invitations_sent_by(session, account_id, now)
        # The system asks, not the person: the actor is what tells this from a request.
        await record_event(
            session,
            ACCOUNT_DELETION_REQUESTED,
            Actor("system", None),
            None,
            Target("account", account_id),
            NoDetails(),
            now,
            operation_id,
        )
        await enqueue(
            session,
            DELETE_ACCOUNT,
            DeleteAccountArguments(
                account_id=account_id, operation_id=operation_id, language=language
            ),
            lock=str(account_id),
        )
    return True


register_task(
    TaskDefinition(name=WARN_INACTIVE_ACCOUNTS, arguments=TickArguments),
    warn_inactive_accounts,
    periodic_cron=WARN_CRON,
)
register_task(
    TaskDefinition(name=DELETE_INACTIVE_ACCOUNTS, arguments=TickArguments),
    delete_inactive_accounts,
    periodic_cron=DELETE_CRON,
)
