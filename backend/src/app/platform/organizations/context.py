"""The organization a request targets, found once for every route under it (ADR-0054).

`require_organization_context` is the one dependency of every route under
`/api/orgs/{organization_id}`: it reads the organization from the path, checks in the database that
the signed-in account is a member, and returns an immutable `OrganizationContext` that services
receive as an argument. It runs in its own short transaction, closed before the route starts.

"The organization does not exist" and "the account is not a member" are one answer, the `404`
`not_found`, built the same way and after the same single query, so neither the body nor the time
reveals which one it was. A request with no usable session is a `401` first: the caller is not
known, so there is no membership to check. The refusal is raised, since a dependency cannot return
a value to the route (ADR-0091).

Not built yet: the second check made by `unit_of_work` itself each time a route opens one, with a
shared lock on the membership row (ADR-0054; the routes of `routes.py` make it with `lock_role`
of `service.py`); the rate limiting of repeated refusals (ADR-0085); and `Cache-Control: private,
no-store` on the answers of these routes.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from foundation_auth.reauthentication import CurrentSession
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.current_session import NO_STORE, require_session
from app.core.problem_codes import NOT_FOUND
from app.core.problems import ProblemError
from app.core.unit_of_work import engine_of, unit_of_work
from app.platform.organizations.models import Membership
from app.platform.organizations.permissions import Role

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrganizationContext:
    """The organization a request acts in and the role the signed-in account holds there."""

    organization_id: uuid.UUID
    account_id: uuid.UUID
    role: Role


async def find_organization_context(
    session: AsyncSession, organization_id: uuid.UUID, account_id: uuid.UUID
) -> OrganizationContext | None:
    """The context of an account in an organization, or `None` when it holds no membership there.

    One query on the membership, so an organization that does not exist and one the account is not
    in cost the same.
    """
    role = await session.scalar(
        select(Membership.role).where(
            Membership.organization_id == organization_id, Membership.account_id == account_id
        )
    )
    if role is None:
        return None
    return OrganizationContext(organization_id, account_id, Role(role))


async def require_organization_context(
    organization_id: uuid.UUID,
    request: Request,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> OrganizationContext:
    """The context of the organization in the path, or the `404` of a non-member."""
    async with unit_of_work(engine_of(request)) as session:
        context = await find_organization_context(session, organization_id, current.account_id)
    if context is None:
        # Identifiers only, never a name or an address (ADR-0050). Rate limiting of repeated
        # refusals (ADR-0085) is not built yet.
        logger.warning(
            "organization refused, no membership",
            extra={"organization_id": str(organization_id), "account_id": str(current.account_id)},
        )
        raise ProblemError(NOT_FOUND, headers=NO_STORE)
    return context
