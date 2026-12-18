"""The transactional extension of sign-up: the personal organization (ADR-0072).

It runs on the session of the sign-up transaction and calls no network: when it raises, the
account, the organization and the queued email are all rolled back.
"""

import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from consumer_app.ports import write_outbox
from consumer_app.tables import organizations

# What the application does for an account just created: the session, the account, the extra
# field the person sent and the address.
Extension = Callable[[AsyncSession, uuid.UUID, str, str], Awaitable[None]]


async def create_personal_organization(
    session: AsyncSession, account_id: uuid.UUID, organization_name: str, address: str
) -> None:
    """Create the organization named by the extra sign-up field, and queue a welcome email."""
    await session.execute(
        insert(organizations).values(id=uuid.uuid7(), account_id=account_id, name=organization_name)
    )
    await write_outbox(session, kind="Welcome", recipient=address, language="en", token=None)


class ExtensionFailedError(Exception):
    """A deliberate failure of an extension, for the tests."""


async def failing_extension(
    session: AsyncSession, account_id: uuid.UUID, organization_name: str, address: str
) -> None:
    """Write everything the real one does, then fail: nothing of it may remain."""
    await create_personal_organization(session, account_id, organization_name, address)
    raise ExtensionFailedError
