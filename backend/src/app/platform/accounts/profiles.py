"""The profile every account has from sign-up, changed by its account (ADR-0072, ADR-0067)."""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.accounts.models import Profile


@dataclass(frozen=True)
class StoredProfile:
    """The profile as stored: the display name, `None` until one is given, and the version."""

    display_name: str | None
    version: int


@dataclass(frozen=True)
class ProfileChanged:
    """The change was written; this is the stored state after it."""

    profile: StoredProfile


@dataclass(frozen=True)
class ProfileVersionChanged:
    """The profile is no longer at the version the change started from: nothing was written."""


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


async def read_profile(session: AsyncSession, account_id: uuid.UUID) -> StoredProfile | None:
    """The account's profile, or `None` once the account's deletion has removed it."""
    row = (
        await session.execute(
            select(Profile.display_name, Profile.version).where(Profile.account_id == account_id)
        )
    ).one_or_none()
    return None if row is None else StoredProfile(row.display_name, row.version)


async def change_display_name(
    session: AsyncSession,
    account_id: uuid.UUID,
    display_name: str | None,
    from_version: int,
    changed_at: dt.datetime,
) -> ProfileChanged | ProfileVersionChanged:
    """Give the profile another name, or none, if it is still at `from_version`: one statement."""
    version = await session.scalar(
        update(Profile)
        .where(Profile.account_id == account_id, Profile.version == from_version)
        .values(display_name=display_name, version=Profile.version + 1, updated_at=changed_at)
        .returning(Profile.version)
    )
    if version is None:
        return ProfileVersionChanged()
    return ProfileChanged(StoredProfile(display_name, version))
