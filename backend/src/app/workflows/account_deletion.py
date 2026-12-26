"""The task that completes an account's deletion, after the account was blocked (C08, ADR-0072).

The route blocked the account and queued this task in one transaction, so nothing here can be
reached by the person any more. The steps run in this order, each in its own transaction, so a
task that is stopped or fails goes on from where it was when it runs again (ADR-0052, ADR-0080):

1. each organization the account belongs to: deleted if it is the account's personal one or holds
   nobody else, else the account leaves it (a new owner is named if it was the last, which only
   happens when somebody joined after the request);
2. the invitations the account sent are revoked, its files' objects are queued for deletion and
   its idempotency keys are deleted;
3. last, in one transaction: the profile, the settings and the terms acceptances are deleted, and
   the package deletes its own data, anonymizes the address, and writes the confirmation email,
   which still holds the address the account had; then the mark of an undeliverable address,
   which names that address, is deleted.

A task that gives up (its last attempt fails or is aborted, or its worker dies during it) writes
`account.deletion_failed`, linked to the request by its operation; the account stays blocked and the periodic task below
queues the completion again.

Every step can run again with no further effect. The objects are removed by their own tasks,
queued in the same transactions as the rows they belong to (ADR-0059).
"""

import asyncio
import datetime as dt
import logging
import uuid
from dataclasses import dataclass

from foundation_auth.account_deletion import (
    AccountAlreadyDeleted,
    AccountDeleted,
    account_deletion_is_unfinished,
    account_is_being_deleted,
    accounts_to_resume,
    finalize_account_deletion,
)
from foundation_auth.sign_in import Occasion
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.clock import utc_now
from app.core.config import Settings, load_settings
from app.core.database import create_database_engine
from app.core.identifiers import new_identifier
from app.core.request_id import current_request_id
from app.core.unit_of_work import unit_of_work
from app.platform.accounts.api import (
    DELETE_ACCOUNT,
    DeleteAccountArguments,
    EmailContext,
    OutboxEmails,
    delete_account_data,
)
from app.platform.audit.api import (
    ACCOUNT_DELETION_COMPLETED,
    ACCOUNT_DELETION_FAILED,
    MEMBERSHIP_LEFT,
    MEMBERSHIP_ROLE_CHANGED,
    ORGANIZATION_DELETED,
    Actor,
    NoDetails,
    RoleChangeDetails,
    RoleDetails,
    Target,
    account_actor,
    operation_has_event,
    record_event,
)
from app.platform.email.api import delete_marks_of_account
from app.platform.files.api import delete_files_of_account
from app.platform.idempotency.api import delete_keys_of_account
from app.platform.organizations.api import (
    MembershipEnded,
    OrganizationDeletedWithAccount,
    end_membership_for_deletion,
    organization_ids_of,
    revoke_invitations_sent_by,
)
from app.platform.tasks.api import TaskDefinition, TaskRun, enqueue, register_task
from app.workflows.organization_cleanups import ORGANIZATION_CLEANUPS

logger = logging.getLogger(__name__)

# Retried for about five hours (5, 25, 125, 625, 3125 and 15625 seconds): a storage or a mail
# server that is away comes back, and the account stays blocked meanwhile.
RETRIES = 6
BACKOFF_BASE_SECONDS = 5


@dataclass(frozen=True)
class DeletionCounts:
    """What a run did, for the log: numbers only, never an identifier of a person's data."""

    organizations_deleted: int
    memberships_ended: int
    finalized: bool


async def delete_account(arguments: DeleteAccountArguments, run: TaskRun) -> None:
    """Complete the deletion of a blocked account; idempotent, resumable.

    A failure or an abort is retried; when the last attempt fails or is aborted, it writes
    `account.deletion_failed` before it raises, so the give-up is on record (ADR-0077).
    """
    settings = load_settings()
    engine = create_database_engine(settings)
    try:
        try:
            if settings.public_url is None:
                # Before anything is deleted: the confirmation needs it, and the task is retried.
                raise RuntimeError(
                    "an account deletion needs APP_PUBLIC_URL to make its confirmation"
                )
            counts = await complete_account_deletion(engine, settings, arguments)
        except asyncio.CancelledError:
            # Aborted (ADR-0080): the library retries an aborted job like a failed one while
            # attempts remain (ADR-0211), so only the last attempt gives up; its event is
            # shielded from the cancellation that is under way.
            if run.is_last_attempt:
                await asyncio.shield(record_give_up_or_log(engine, arguments))
            raise
        except Exception:
            if run.is_last_attempt:
                await record_give_up_or_log(engine, arguments)
            raise
    finally:
        await engine.dispose()
    logger.info(
        "account deletion: %d organizations deleted, %d memberships ended, finalized: %s",
        counts.organizations_deleted,
        counts.memberships_ended,
        counts.finalized,
    )


async def record_give_up_or_log(engine: AsyncEngine, arguments: DeleteAccountArguments) -> None:
    """Write the give-up event; if that fails too, log it, so the error that is raised stays the
    original one, the one the worker records and the operator reads."""
    try:
        await record_give_up(engine, arguments)
    except Exception:
        logger.exception("the give-up of an account deletion could not be recorded")


async def record_give_up(engine: AsyncEngine, arguments: DeleteAccountArguments) -> None:
    """Write `account.deletion_failed`, linked to the request by its `operation_id`.

    Only while the deletion is unfinished: one that is finished already, or was never blocked,
    has nothing to give up. Only once per operation: a worker can die just after its last attempt
    wrote the event, and the sweep of stalled jobs then gives the same deletion up again. The first
    read locks the account's row, so two give-ups at the same time write one event.
    """
    async with unit_of_work(engine) as session:
        if not await account_deletion_is_unfinished(session, arguments.account_id):
            return
        if await operation_has_event(
            session, ACCOUNT_DELETION_FAILED, None, arguments.operation_id
        ):
            return
        await record_event(
            session,
            ACCOUNT_DELETION_FAILED,
            account_actor(arguments.account_id),
            None,
            Target("account", arguments.account_id),
            NoDetails(),
            utc_now(),
            arguments.operation_id,
        )


async def give_up_deletion(arguments: DeleteAccountArguments) -> None:
    """Record the give-up of a worker that died on the last attempt; raises when it cannot."""
    engine = create_database_engine(load_settings())
    try:
        await record_give_up(engine, arguments)
    finally:
        await engine.dispose()


async def complete_account_deletion(
    engine: AsyncEngine, settings: Settings, arguments: DeleteAccountArguments
) -> DeletionCounts:
    account_id = arguments.account_id
    async with unit_of_work(engine) as session:
        if not await account_is_being_deleted(session, account_id):
            # A bug of the caller: the route blocks the account in the transaction that queues this.
            raise RuntimeError("the account to delete is not being deleted")
        organization_ids = await organization_ids_of(session, account_id)
    # First, so the objects of the account's own files are queued before the organization that
    # holds their rows is deleted: a task stopped later leaves none without a job.
    async with unit_of_work(engine) as session:
        await delete_files_of_account(session, account_id)
    deleted = ended = 0
    for organization_id in organization_ids:
        async with unit_of_work(engine) as session:
            outcome = await end_membership_for_deletion(
                session, organization_id, account_id, ORGANIZATION_CLEANUPS
            )
            now = utc_now()
            match outcome:
                case OrganizationDeletedWithAccount():
                    deleted += 1
                    await record_event(
                        session,
                        ORGANIZATION_DELETED,
                        account_actor(account_id),
                        organization_id,
                        Target("organization", organization_id),
                        NoDetails(),
                        now,
                    )
                case MembershipEnded():
                    ended += 1
                    await _record_departure(session, outcome, account_id, now)
                case _:
                    pass
    async with unit_of_work(engine) as session:
        await revoke_invitations_sent_by(session, account_id, utc_now())
        await delete_keys_of_account(session, account_id)
    return DeletionCounts(deleted, ended, await _finalize(engine, settings, arguments))


async def _record_departure(
    session: AsyncSession, outcome: MembershipEnded, account_id: uuid.UUID, now: dt.datetime
) -> None:
    await record_event(
        session,
        MEMBERSHIP_LEFT,
        account_actor(account_id),
        outcome.organization_id,
        Target("account", account_id),
        RoleDetails(role=outcome.role.value),
        now,
    )
    if outcome.promoted is not None and outcome.promoted_role is not None:
        # Nobody asked for this change: the system names the earliest member as owner.
        await record_event(
            session,
            MEMBERSHIP_ROLE_CHANGED,
            Actor("system", None),
            outcome.organization_id,
            Target("account", outcome.promoted),
            RoleChangeDetails(previous_role=outcome.promoted_role.value, role="owner"),
            now,
        )


async def _finalize(
    engine: AsyncEngine, settings: Settings, arguments: DeleteAccountArguments
) -> bool:
    emails = OutboxEmails(
        EmailContext(
            public_url=str(settings.public_url),
            application=settings.application_name,
            link_lifetime_seconds=0,
        )
    )
    async with unit_of_work(engine) as session:
        now = utc_now()
        await delete_account_data(session, arguments.account_id)
        outcome = await finalize_account_deletion(
            session,
            emails,
            arguments.account_id,
            arguments.language,
            Occasion(now, current_request_id.get()),
        )
        if isinstance(outcome, AccountAlreadyDeleted):
            return False
        if not isinstance(outcome, AccountDeleted):
            # The account was never blocked: a bug, so nothing of this block is kept.
            raise RuntimeError("the account to delete is not being deleted")
        # After the package locked the account row: an event applied meanwhile has committed or
        # waits for it, and finds the account no longer active (ADR-0041). The mark holds the
        # address the account had.
        await delete_marks_of_account(session, arguments.account_id)
        await record_event(
            session,
            ACCOUNT_DELETION_COMPLETED,
            account_actor(arguments.account_id),
            None,
            Target("account", arguments.account_id),
            NoDetails(),
            now,
            arguments.operation_id,
        )
    return True


RESUME_DELETIONS = "platform.accounts.resume_deletions"
# Hourly, off the hour: a deletion whose task gave up (a storage away for hours, a task the worker
# did not know during a deployment) is queued again, since the person cannot ask a second time.
RESUME_CRON = "37 * * * *"
RESUME_BATCH = 100


class ResumeArguments(BaseModel):
    """A periodic call passes only the tick's time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    timestamp: int


async def resume_deletions(_: ResumeArguments, __: TaskRun) -> None:
    """Queue the completion of every account that is blocked and not yet deleted; idempotent.

    A job still pending or running for the account is not doubled: the queue's lock per account
    refuses a second pending one. The language of the confirmation is the first one offered, and
    the audit events of such a deletion are linked by a new operation identifier.
    """
    settings = load_settings()
    engine = create_database_engine(settings)
    try:
        async with unit_of_work(engine) as session:
            for account_id in await accounts_to_resume(session, RESUME_BATCH):
                await enqueue(
                    session,
                    DELETE_ACCOUNT,
                    DeleteAccountArguments(
                        account_id=account_id,
                        operation_id=new_identifier(),
                        language=settings.enabled_locales[0],
                    ),
                    lock=str(account_id),
                    queueing_lock=str(account_id),
                )
    finally:
        await engine.dispose()


register_task(
    TaskDefinition(name=RESUME_DELETIONS, arguments=ResumeArguments),
    resume_deletions,
    periodic_cron=RESUME_CRON,
)
register_task(
    DELETE_ACCOUNT,
    delete_account,
    retries=RETRIES,
    backoff_base_seconds=BACKOFF_BASE_SECONDS,
    give_up=give_up_deletion,
)
