"""The profile every account has from sign-up (ADR-0072)."""

import datetime as dt
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.accounts.models import Profile


async def create_profile(
    session: AsyncSession, account_id: uuid.UUID, created_at: dt.datetime
) -> None:
    """Write the account's empty profile on the caller's session; the caller owns the transaction."""
    session.add(
        Profile(
            account_id=account_id,
            display_name=None,
            created_at=created_at,
            updated_at=created_at,
        )
    )
    await session.flush()
