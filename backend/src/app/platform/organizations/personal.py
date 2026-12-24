"""The personal organization every account receives at sign-up (ADR-0044, ADR-0054, C11).

It is written on the caller's session, in the transaction that creates the account: both exist or
neither does. It is never shared and never left, so its one membership is the account's, as owner.
"""

import datetime as dt
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.identifiers import new_identifier
from app.platform.organizations.account_export import read_personal_organization_id
from app.platform.organizations.models import OWNER, Membership, Organization


async def read_default_organization_id(session: AsyncSession, account_id: uuid.UUID) -> uuid.UUID:
    """The organization the account lands in (ADR-0054): its personal one.

    The last organization used, which ADR-0054 puts first, is not recorded yet.
    """
    organization_id = await read_personal_organization_id(session, account_id)
    if organization_id is None:
        # Written with the account and deleted with it only: a fault, never an outcome (ADR-0091).
        raise LookupError("the account has no personal organization")
    return organization_id


async def create_personal_organization(
    session: AsyncSession, account_id: uuid.UUID, created_at: dt.datetime
) -> uuid.UUID:
    """Write the account's personal organization and its owner's membership; return its identifier.

    The caller owns the transaction. A second call for one account fails on the database's
    unique constraint: an account has at most one personal organization.
    """
    organization_id = new_identifier()
    session.add(
        Organization(
            id=organization_id,
            is_personal=True,
            personal_account_id=account_id,
            name=None,
            created_at=created_at,
        )
    )
    # The organization first: the membership refers to it.
    await session.flush()
    session.add(
        Membership(
            id=new_identifier(),
            organization_id=organization_id,
            account_id=account_id,
            role=OWNER,
            created_at=created_at,
        )
    )
    await session.flush()
    return organization_id
