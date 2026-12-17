"""What the application holds of an account, and the task that completes its deletion (C08, ADR-0072).

The route (`deletion_routes.py`) blocks the account and queues `DELETE_ACCOUNT` in one
transaction. The handler of the task is in `app.workflows.account_deletion`, since it also cleans
up the features' data; this module declares the task, and deletes the three tables the application
keeps for an account: its profile (name, avatar), its settings and the terms it accepted.
"""

import uuid

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.accounts.models import AccountSettingsRow, Profile, TermsAcceptance
from app.platform.tasks.api import TaskDefinition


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
