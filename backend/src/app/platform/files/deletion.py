"""The task that removes the objects of a deleted organization (ADR-0059, C11).

Deleting an organization removes its `files` rows in its own transaction, so no row is left to
mark `deleting`. The key of the objects is recorded another way, as ADR-0059 allows: a job, written
in the same transaction, that holds the organization's identifier. The task lists what is stored
under the organization's prefixes and deletes it; it is idempotent.
"""

import uuid

from pydantic import BaseModel, ConfigDict

from app.core.storage import FileStorage
from app.platform.tasks.api import TaskDefinition


class DeleteOrganizationObjectsArguments(BaseModel):
    """The job carries the organization's identifier only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    organization_id: uuid.UUID


DELETE_ORGANIZATION_OBJECTS = TaskDefinition(
    name="platform.files.delete_organization_objects",
    arguments=DeleteOrganizationObjectsArguments,
)


class DeleteAccountObjectsArguments(BaseModel):
    """The job carries the account's identifier only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: uuid.UUID


# The files of an account (the data export, an avatar) are kept under `account/{account_id}/`,
# not under the organization they are filed in (ADR-0055): the deletion of the account removes them.
DELETE_ACCOUNT_OBJECTS = TaskDefinition(
    name="platform.files.delete_account_objects",
    arguments=DeleteAccountObjectsArguments,
)


def prefixes_of(organization_id: uuid.UUID, policy_names: list[str]) -> list[str]:
    """Where an organization's objects live: its final keys, and the staging keys of each use."""
    return [
        f"org/{organization_id}/",
        *(f"staging/{policy}/org/{organization_id}/" for policy in policy_names),
    ]


def account_prefixes_of(account_id: uuid.UUID, policy_names: list[str]) -> list[str]:
    """Where an account's objects live: its final keys, and the staging keys of each use."""
    return [
        f"account/{account_id}/",
        *(f"staging/{policy}/account/{account_id}/" for policy in policy_names),
    ]


async def _remove_prefixes(storage: FileStorage, prefixes: list[str]) -> int:
    removed = 0
    for prefix in prefixes:
        keys = [stored.key async for stored in storage.list_prefix(prefix)]
        for key in keys:
            await storage.delete(key)
        removed += len(keys)
    return removed


async def remove_organization_objects(
    storage: FileStorage, organization_id: uuid.UUID, policy_names: list[str]
) -> int:
    """Delete every object under the organization's prefixes; return how many."""
    return await _remove_prefixes(storage, prefixes_of(organization_id, policy_names))


async def remove_account_objects(
    storage: FileStorage, account_id: uuid.UUID, policy_names: list[str]
) -> int:
    """Delete every object under the account's prefixes; return how many."""
    return await _remove_prefixes(storage, account_prefixes_of(account_id, policy_names))
