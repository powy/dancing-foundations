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


def prefixes_of(organization_id: uuid.UUID, policy_names: list[str]) -> list[str]:
    """Where an organization's objects live: its final keys, and the staging keys of each use."""
    return [
        f"org/{organization_id}/",
        *(f"staging/{policy}/org/{organization_id}/" for policy in policy_names),
    ]


async def remove_organization_objects(
    storage: FileStorage, organization_id: uuid.UUID, policy_names: list[str]
) -> int:
    """Delete every object under the organization's prefixes; return how many."""
    removed = 0
    for prefix in prefixes_of(organization_id, policy_names):
        keys = [stored.key async for stored in storage.list_prefix(prefix)]
        for key in keys:
            await storage.delete(key)
        removed += len(keys)
    return removed
