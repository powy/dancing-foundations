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

The second check is `work.py`'s `organization_unit_of_work`, which asks again, under a lock, each
time a route opens a block. Repeated refusals are counted per account and answered `429` over the
limit (ADR-0085); `core/private_responses.py` adds `Cache-Control: private, no-store` to every
answer under `/api/orgs`.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from foundation_auth.rate_limit import Limited, Quota, Scope
from foundation_auth.reauthentication import CurrentSession
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.current_session import NO_STORE, require_session
from app.core.problem_codes import NOT_FOUND, TOO_MANY_REQUESTS
from app.core.problems import ProblemError
from app.core.rate_limiting import count_quotas, fingerprint_key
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
        # Identifiers only, never a name or an address (ADR-0050).
        logger.warning(
            "organization refused, no membership",
            extra={"organization_id": str(organization_id), "account_id": str(current.account_id)},
        )
        await _limit_refusals(request, current.account_id)
        raise ProblemError(NOT_FOUND, headers=NO_STORE)
    return context


async def _limit_refusals(request: Request, account_id: uuid.UUID) -> None:
    """Count one refusal against the account; raise the `429` once it is over its limit.

    Only refusals are counted, one counter per account whatever organization it tried, so probing
    is limited and a member's own requests never are. The count is committed before the answer
    (ADR-0085). The answer over the limit is the same for an organization that exists and one that
    does not, so it tells nothing more than the `404`. A limiter that is down, or no secret in
    production, lets the `404` through and logs: a limit on repeated "not found" protects nothing
    sensitive by itself (ADR-0085, point 9).
    """
    settings: Settings = request.app.state.settings
    secret = settings.rate_limit_secret_bytes()
    if secret is None:
        logger.error(
            "rate limiting needs APP_RATE_LIMIT_SECRET in production: refusals not limited"
        )
        return
    quota = Quota(
        fingerprint_key(secret, "organization-refusal", str(account_id)),
        Scope.IDENTIFIER,
        settings.rate_limit_organization_refusal_max,
        settings.rate_limit_organization_refusal_window_seconds,
    )
    decision = await count_quotas(request, "organization refusal", [quota])
    if isinstance(decision, Limited):
        raise ProblemError(
            TOO_MANY_REQUESTS,
            headers={"Retry-After": str(decision.retry_after_seconds), **NO_STORE},
        )
