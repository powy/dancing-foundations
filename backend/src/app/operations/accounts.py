"""The account commands: find, block, unblock, revoke sessions, start deletion (ADR-0074)."""

import uuid
from typing import assert_never

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.operator import OperatorContext
from app.core.unit_of_work import unit_of_work
from app.operations.result import (
    DONE_EXIT_CODE,
    CommandResult,
    instant_text,
    refused,
)
from app.operations.transaction import run_operation
from app.platform.accounts.api import (
    AccountSummary,
    Done,
    NoPublicUrl,
    NoSuchAccount,
    OwnsTeamOrganizations,
    WrongStatus,
    block_account,
    find_account_by_email,
    find_account_by_id,
    revoke_sessions,
    start_account_deletion,
    unblock_account,
)


def _summary_document(summary: AccountSummary) -> dict[str, object]:
    return {
        "id": summary.id,
        "status": summary.status,
        "email": summary.masked_email,
        "created_at": summary.created_at,
        "deleted_at": summary.deleted_at,
        "sign_in_methods": [
            {
                "kind": "password" if method.is_password else "provider",
                "issuer": None if method.is_password else method.issuer,
            }
            for method in summary.sign_in_methods
        ],
    }


def _summary_lines(summary: AccountSummary) -> tuple[str, str]:
    methods = ", ".join(
        "password" if method.is_password else method.issuer for method in summary.sign_in_methods
    )
    return (
        f"{summary.id}  {summary.status}  {summary.masked_email}  "
        f"created {instant_text(summary.created_at)}",
        f"  sign-in methods: {methods or 'none'}",
    )


async def find(
    engine: AsyncEngine, *, account_id: uuid.UUID | None, address: str | None
) -> CommandResult:
    """Show one account by identifier or by address, with its sign-in methods; the address is masked."""
    async with unit_of_work(engine) as session:
        if account_id is not None and address is not None:
            return refused("give --id or --email, not both")
        if account_id is not None:
            found = await find_account_by_id(session, account_id)
        elif address is not None:
            found = await find_account_by_email(session, address)
        else:
            return refused("give --id or --email")
    if found is None:
        return refused("no such account")
    return CommandResult(
        DONE_EXIT_CODE,
        {"ok": True, "account": _summary_document(found)},
        _summary_lines(found),
    )


def _counts_text(done: Done, *, dry_run: bool) -> str:
    """What the action ended, for the line a person reads: ` (…)`, or nothing when it ended none."""
    would_be = "would be " if dry_run else ""
    parts = [
        f"{count} {what}"
        for count, what in (
            (done.sessions_removed, f"sessions {would_be}removed"),
            (done.invitations_revoked, f"invitations {would_be}revoked"),
        )
        if count
    ]
    return f" ({', '.join(parts)})" if parts else ""


def _describe(
    outcome: Done | NoSuchAccount | WrongStatus | OwnsTeamOrganizations | NoPublicUrl,
    *,
    verb: str,
    dry_run: bool,
) -> CommandResult:
    """The result of one account action, from the service's outcome."""
    match outcome:
        case Done(account_id=account_id, operation_id=operation_id):
            prefix = "would " if dry_run else ""
            line = f"{prefix}{verb} {account_id}{_counts_text(outcome, dry_run=dry_run)}"
            return CommandResult(
                DONE_EXIT_CODE,
                {
                    "ok": True,
                    "dry_run": dry_run,
                    "account_id": account_id,
                    **({} if dry_run else {"operation_id": operation_id}),
                    "sessions_removed": outcome.sessions_removed,
                    **(
                        {}
                        if outcome.invitations_revoked is None
                        else {"invitations_revoked": outcome.invitations_revoked}
                    ),
                },
                (line,),
            )
        case NoSuchAccount():
            return refused("no such account")
        case WrongStatus(status=status):
            return refused(f"the account is {status}: the action needs another status")
        case OwnsTeamOrganizations(organization_ids=organization_ids):
            listed = ", ".join(str(identifier) for identifier in organization_ids)
            return refused(
                f"the account is the only owner of organizations with other members: {listed}"
            )
        case NoPublicUrl():
            return refused("APP_PUBLIC_URL is not set: the confirmation email needs it")
        case unreachable:
            assert_never(unreachable)


async def block(
    engine: AsyncEngine, account_id: uuid.UUID, context: OperatorContext, *, dry_run: bool
) -> CommandResult:
    now = utc_now()
    outcome = await run_operation(
        engine, lambda session: block_account(session, account_id, context, now), dry_run=dry_run
    )
    return _describe(outcome, verb="block", dry_run=dry_run)


async def unblock(
    engine: AsyncEngine, account_id: uuid.UUID, context: OperatorContext, *, dry_run: bool
) -> CommandResult:
    now = utc_now()
    outcome = await run_operation(
        engine,
        lambda session: unblock_account(session, account_id, context, now),
        dry_run=dry_run,
    )
    return _describe(outcome, verb="unblock", dry_run=dry_run)


async def revoke(
    engine: AsyncEngine, account_id: uuid.UUID, context: OperatorContext, *, dry_run: bool
) -> CommandResult:
    now = utc_now()
    outcome = await run_operation(
        engine,
        lambda session: revoke_sessions(session, account_id, context, now),
        dry_run=dry_run,
    )
    return _describe(outcome, verb="revoke the sessions of", dry_run=dry_run)


async def start_deletion(  # noqa: PLR0913 - the command's own inputs
    engine: AsyncEngine,
    account_id: uuid.UUID,
    context: OperatorContext,
    *,
    language: str,
    public_url_is_set: bool,
    dry_run: bool,
) -> CommandResult:
    """Block the account and queue the task that completes its deletion (C08)."""
    now = utc_now()
    outcome = await run_operation(
        engine,
        lambda session: start_account_deletion(
            session,
            account_id,
            context,
            now,
            language=language,
            public_url_is_set=public_url_is_set,
        ),
        dry_run=dry_run,
    )
    return _describe(outcome, verb="start the deletion of", dry_run=dry_run)
