"""The date of an account's last activity (C08, ADR-0079): `accounts.last_active_at`.

A sign-in writes it, and the use of a session writes it at most once a day. Writing it also empties
`inactivity_warned_at`, so a person who comes back cancels the deletion an inactivity warning
announced (`inactivity.py`). Kept apart from `inactivity.py` so the session statements can use it.
"""

import datetime as dt
import uuid
from typing import Final

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from foundation_auth.tables import accounts

# `last_active_at` is written at most this often by the use of a session; a sign-in always writes it.
ACTIVITY_INTERVAL: Final = dt.timedelta(days=1)


async def record_activity(session: AsyncSession, account_id: uuid.UUID, now: dt.datetime) -> None:
    """Note that the account was active at `now`, and cancel the warning it may have had.

    It never moves the date backward, so two requests at once leave the later one (`greatest`
    ignores an empty date, which an account nothing measured yet has).
    """
    await session.execute(
        update(accounts)
        .where(accounts.c.id == account_id)
        .values(
            last_active_at=func.greatest(accounts.c.last_active_at, now),
            inactivity_warned_at=None,
        )
    )


def activity_is_due(now: dt.datetime, last_active_at: dt.datetime | None) -> bool:
    """Whether the use of a session should write the account's activity again (never written: yes)."""
    return last_active_at is None or now - last_active_at >= ACTIVITY_INTERVAL
