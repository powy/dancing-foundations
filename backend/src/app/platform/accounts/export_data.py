"""What the data export reads of the account itself: its profile, settings and terms (C08, C09).

Read only, as plain values; the export writes them into `data.json`. The memberships and the
organizations' data are read by their own capabilities, and the address by the authentication
package, which owns it.
"""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from foundation_auth.account_deletion import account_is_being_deleted
from foundation_auth.account_view import read_account_view
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.accounts.account_settings import read_settings
from app.platform.accounts.models import Profile, TermsAcceptance


@dataclass(frozen=True)
class AcceptedTerms:
    version: str
    accepted_at: dt.datetime


@dataclass(frozen=True)
class AccountExport:
    """The account's own data, as the export lists it."""

    account_id: uuid.UUID
    email: str
    email_verified: bool
    display_name: str | None
    settings: dict[str, Any]
    terms: tuple[AcceptedTerms, ...]


async def account_may_be_exported(session: AsyncSession, account_id: uuid.UUID) -> bool:
    """Whether the account still has access: it exists and is not blocked for its deletion.

    Asked again each time the export task writes (ADR-0052), since access can be revoked
    between the request and the delivery.
    """
    if await account_is_being_deleted(session, account_id):
        return False
    return await read_account_view(session, account_id) is not None


async def read_account_for_export(
    session: AsyncSession, account_id: uuid.UUID
) -> AccountExport | None:
    """The account's data, or `None` when the account does not exist."""
    view = await read_account_view(session, account_id)
    if view is None:
        return None
    display_name = await session.scalar(
        select(Profile.display_name).where(Profile.account_id == account_id)
    )
    terms = await session.execute(
        select(TermsAcceptance.version, TermsAcceptance.accepted_at)
        .where(TermsAcceptance.account_id == account_id)
        .order_by(TermsAcceptance.accepted_at, TermsAcceptance.version)
    )
    return AccountExport(
        account_id=account_id,
        email=view.email,
        email_verified=view.email_verified,
        display_name=display_name,
        settings=(await read_settings(session, account_id)).document,
        terms=tuple(AcceptedTerms(version, accepted_at) for version, accepted_at in terms),
    )
