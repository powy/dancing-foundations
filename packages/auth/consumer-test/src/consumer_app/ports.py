"""The email port of the package, implemented as a row of an outbox table (ADR-0072).

The row is written in the caller's transaction, so an email leaves a trace only when the
operation commits. Nothing here sends: the consumer's tests read the rows.
"""

import math
import time
import uuid
from dataclasses import dataclass

from foundation_auth.password_reset import ResetEmail
from foundation_auth.rate_limit import Consumption
from foundation_auth.sign_up import AuthEmail
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from consumer_app.tables import outbox


@dataclass(frozen=True)
class OutboxEmails:
    """Implements `EmailPort` and `ResetEmailPort`."""

    async def queue(self, session: AsyncSession, email: AuthEmail | ResetEmail) -> None:
        await write_outbox(
            session,
            kind=type(email).__name__,
            recipient=email.recipient,
            language=email.language,
            token=getattr(email, "token", None),
        )


async def write_outbox(
    session: AsyncSession, *, kind: str, recipient: str, language: str, token: str | None
) -> None:
    await session.execute(
        insert(outbox).values(
            id=uuid.uuid7(), kind=kind, recipient=recipient, language=language, token=token
        )
    )


class MemoryRateLimitStore:
    """The rate-limit port (ADR-0072's third) implemented by the application: counts in memory.

    A fixed window per key, cut from the clock. Enough for one process; a real application
    shares its counters (the package ships a PostgreSQL store for that).
    """

    def __init__(self) -> None:
        self._counts: dict[tuple[str, int], int] = {}

    async def consume(self, session: AsyncSession, key: str, window_seconds: int) -> Consumption:
        del session
        now = time.time()  # noqa: TID251 - the store's own clock
        window = int(now // window_seconds)
        count = self._counts.get((key, window), 0) + 1
        self._counts[key, window] = count
        return Consumption(
            count=count, retry_after_seconds=max(1, math.ceil((window + 1) * window_seconds - now))
        )
