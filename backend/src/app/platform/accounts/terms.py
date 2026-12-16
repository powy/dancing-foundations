"""The acceptance of the terms of use, recorded per account and version (C09)."""

import datetime as dt
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.accounts.models import TermsAcceptance


def is_current_version(submitted: str, current: str) -> bool:
    """Whether the version a person accepted is the one in force.

    A person accepts the version they were shown; a client that shows an older text is refused,
    so no acceptance is recorded for words the person did not read.
    """
    return submitted == current


async def record_acceptance(
    session: AsyncSession, account_id: uuid.UUID, version: str, accepted_at: dt.datetime
) -> None:
    """Write the acceptance on the caller's session; the caller owns the transaction."""
    session.add(TermsAcceptance(account_id=account_id, version=version, accepted_at=accepted_at))
    await session.flush()
