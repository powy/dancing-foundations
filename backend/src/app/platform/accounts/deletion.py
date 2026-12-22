"""What the application holds of an account, and the task that completes its deletion (C08, ADR-0072).

The route (`deletion_routes.py`) blocks the account and queues `DELETE_ACCOUNT` in one
transaction. The handler of the task is in `app.workflows.account_deletion`, since it also cleans
up the features' data; this module declares the task, and deletes the three tables the application
keeps for an account: its profile (name, avatar), its settings and the terms it accepted.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from foundation_auth.account_deletion import AccountNotActive, block_account_for_deletion
from foundation_auth.sign_in import Occasion
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.request_id import current_request_id
from app.platform.accounts.models import AccountSettingsRow, Profile, TermsAcceptance
from app.platform.organizations.api import (
    organizations_left_without_owner,
    revoke_invitations_sent_by,
)
from app.platform.tasks.api import TaskDefinition, enqueue


class DeleteAccountArguments(BaseModel):
    """The job carries identifiers and the language of the confirmation, no personal data."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: uuid.UUID
    # Links the two audit events of the deletion, its request and its completion (ADR-0077).
    operation_id: uuid.UUID
    language: str


DELETE_ACCOUNT = TaskDefinition(
    name="platform.accounts.delete_account", arguments=DeleteAccountArguments
)


async def delete_account_data(session: AsyncSession, account_id: uuid.UUID) -> None:
    """Delete the profile, the settings and the terms acceptances of the account; idempotent.

    The interface shows "Deleted account" for an account with no profile (ADR-0072), so nothing
    personal is left in these tables.
    """
    for table in (Profile, AccountSettingsRow, TermsAcceptance):
        await session.execute(delete(table).where(table.account_id == account_id))


@dataclass(frozen=True)
class DeletionBegun:
    """The account is blocked and the task that completes its deletion is queued."""


@dataclass(frozen=True)
class DeletionNotActive:
    """The account is not `active`: another request or an operator blocked it first."""


@dataclass(frozen=True)
class OwnsTeamOrganizations:
    """The account is the only owner of organizations that have other members (C11)."""

    organization_ids: tuple[uuid.UUID, ...]


async def begin_account_deletion(
    session: AsyncSession,
    account_id: uuid.UUID,
    now: dt.datetime,
    *,
    operation_id: uuid.UUID,
    language: str,
) -> DeletionBegun | DeletionNotActive | OwnsTeamOrganizations:
    """The steps both the account's own request and an operator's start a deletion with (C08).

    The organizations are locked and counted first, so a decision is taken before any write; then
    the account is blocked, the invitations it sent are revoked and the task is queued, all in the
    caller's transaction. The caller writes its own audit event (the person's or the operator's).
    """
    blocking = await organizations_left_without_owner(session, account_id)
    if blocking:
        return OwnsTeamOrganizations(tuple(blocking))
    blocked = await block_account_for_deletion(
        session, account_id, Occasion(now, current_request_id.get())
    )
    if isinstance(blocked, AccountNotActive):
        return DeletionNotActive()
    await revoke_invitations_sent_by(session, account_id, now)
    await enqueue(
        session,
        DELETE_ACCOUNT,
        DeleteAccountArguments(account_id=account_id, operation_id=operation_id, language=language),
        lock=str(account_id),
    )
    return DeletionBegun()
