"""The unit of work of a route that acts in an organization (ADR-0054, ADR-0009).

The dependency `require_organization_context` is the check at the edge, in a transaction closed
before the route starts. This is the second check: `organization_unit_of_work` opens the block with
a guard that asks again, inside the block's own transaction, whether the caller still holds a
membership, and returns the role held now. Permissions are then asked of that role (ADR-0047). A
caller who left, or an organization that is gone, ends the block before any of its work, with the
same `404` as the dependency's; a route no longer repeats the check, so it cannot forget it.

The lock a block takes says what it protects, in the one order of ADR-0069 (the organization's row
before the caller's membership), so no two kinds of block wait for each other in a circle:

- `READ`: the membership is read, not locked: a block that only reads.
- `MEMBERSHIP`: the caller's membership is locked `FOR SHARE`: it cannot be removed or changed
  before the block commits.
- `WRITE`: the organization `FOR KEY SHARE`, then the membership `FOR SHARE`: a block that writes
  rows the organization owns; writers do not wait for each other, a deletion or a removal does
  wait for them.
- `EXCLUSIVE`: the organization `FOR UPDATE`, then the membership `FOR SHARE`: a block that can
  end a membership or the organization, which runs alone against the others of that organization.
"""

import enum
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.current_session import NO_STORE
from app.core.problem_codes import NOT_FOUND
from app.core.problems import ProblemError
from app.core.unit_of_work import unit_of_work
from app.platform.organizations.context import OrganizationContext, find_organization_context
from app.platform.organizations.permissions import Role
from app.platform.organizations.service import (
    lock_organization_and_role,
    lock_role,
    lock_role_for_write,
)


class Lock(enum.Enum):
    """What a block locks to keep the caller's membership as it was found."""

    READ = "read"
    MEMBERSHIP = "membership"
    WRITE = "write"
    EXCLUSIVE = "exclusive"


async def _role_now(session: AsyncSession, context: OrganizationContext, lock: Lock) -> Role | None:
    match lock:
        case Lock.READ:
            current = await find_organization_context(
                session, context.organization_id, context.account_id
            )
            return None if current is None else current.role
        case Lock.MEMBERSHIP:
            return await lock_role(session, context)
        case Lock.WRITE:
            return await lock_role_for_write(session, context)
        case Lock.EXCLUSIVE:
            return await lock_organization_and_role(session, context)


@asynccontextmanager
async def organization_unit_of_work(
    engine: AsyncEngine, context: OrganizationContext, *, lock: Lock = Lock.WRITE
) -> AsyncIterator[tuple[AsyncSession, Role]]:
    """A unit of work for the organization of `context`: its session and the role held now.

    Raises the `404` `not_found` when the caller holds no membership any more, or the organization
    is gone, before the block's work starts; the transaction is rolled back.
    """
    roles: list[Role] = []

    async def guard(session: AsyncSession) -> None:
        role = await _role_now(session, context, lock)
        if role is None:
            raise ProblemError(NOT_FOUND, headers=NO_STORE)
        roles.append(role)

    async with unit_of_work(engine, guard=guard) as session:
        yield session, roles[0]
