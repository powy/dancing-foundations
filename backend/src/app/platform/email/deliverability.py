"""What the provider's delivery events tell the application about an address (ADR-0041, ADR-0066).

A hard bounce, a complaint or a suppression marks the account's address undeliverable, with the
reason and the instant of the event. The provider keeps the suppression list and stops delivering
on its own; the mark only lets the application say so to the person (C02).

Events arrive out of order and more than once: the newest event of an account wins, and an event
for an address no account uses any more changes nothing. The mark counts only while the account's
address is still the one it names, which is compared when it is read.
"""

import datetime as dt
import logging
import uuid
from dataclasses import dataclass
from typing import Annotated

from foundation_auth.emails import normalize_email
from foundation_auth.sign_up import ACTIVE
from foundation_auth.tables import accounts
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.email.models import (
    BOUNCED,
    COMPLAINED,
    SUPPRESSED,
    EmailDeliverability,
)

BOUNCE_EVENT = "email.bounced"
COMPLAINT_EVENT = "email.complained"
SUPPRESSION_EVENT = "email.suppressed"
# The only events that change something; the provider's others (sent, delivered, delayed, opened)
# are answered and ignored (ADR-0066 rule 6).
HANDLED_DELIVERY_EVENTS = frozenset({BOUNCE_EVENT, COMPLAINT_EVENT, SUPPRESSION_EVENT})
PERMANENT_BOUNCE = "Permanent"
MAX_RECIPIENTS = 50

logger = logging.getLogger(__name__)


class _Bounce(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str


class _EventData(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    to: Annotated[tuple[str, ...], Field(max_length=MAX_RECIPIENTS)]
    bounce: _Bounce | None = None


class DeliveryEvent(BaseModel):
    """The members of the provider's event this application reads; the others are ignored.

    The provider adds members over time, so an unknown one is not an error (ADR-0047).
    """

    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    created_at: dt.datetime
    data: _EventData


@dataclass(frozen=True)
class UndeliverableMark:
    """An address the provider could not deliver to, and why."""

    address: str
    reason: str
    marked_at: dt.datetime


def reason_of(event: DeliveryEvent) -> str | None:
    """The reason an event marks an address, or `None` when it marks nothing.

    A bounce marks only when it is permanent: a mailbox that is full or a server that is down
    comes back by itself.
    """
    match event.type:
        case "email.bounced":
            if event.data.bounce is not None and event.data.bounce.type == PERMANENT_BOUNCE:
                return BOUNCED
            return None
        case "email.complained":
            return COMPLAINED
        case "email.suppressed":
            return SUPPRESSED
        case _:
            return None


async def apply_delivery_event(session: AsyncSession, payload: str) -> None:
    """Mark the accounts the event names; idempotent, and a stale event changes nothing.

    A payload that does not have the shape of a delivery event is ignored: the provider signed
    it, so refusing it would only make the provider send it again.
    """
    try:
        event = DeliveryEvent.model_validate_json(payload)
    except ValidationError as error:
        # Only where it failed, never what was there: the payload holds addresses (ADR-0050).
        places = sorted({".".join(str(part) for part in item["loc"]) for item in error.errors()})
        logger.warning("a delivery event was ignored: it is not the expected shape (%s)", places)
        return
    reason = reason_of(event)
    if reason is None:
        return
    for recipient in event.data.to:
        address = normalize_email(recipient)
        if address is None:
            continue
        # Locked, and only while active: the account's deletion blocks it, then deletes its mark
        # and anonymizes its address in one transaction, so a mark written after it would keep a
        # deleted person's address for good. Waiting here re-reads the status once it ends.
        account_id = await session.scalar(
            select(accounts.c.id)
            .where(accounts.c.email == address, accounts.c.status == ACTIVE)
            .with_for_update(read=True)
        )
        if account_id is None:
            continue
        statement = insert(EmailDeliverability).values(
            account_id=account_id, address=address, reason=reason, marked_at=event.created_at
        )
        # Atomic and ordered by the event's own instant, not by the order of arrival (rule 5). A
        # row that names another address is of a former one: it gives way whatever its instant.
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[EmailDeliverability.account_id],
                set_={
                    "address": statement.excluded.address,
                    "reason": statement.excluded.reason,
                    "marked_at": statement.excluded.marked_at,
                },
                where=or_(
                    EmailDeliverability.address != statement.excluded.address,
                    EmailDeliverability.marked_at <= statement.excluded.marked_at,
                ),
            )
        )


async def undeliverable_mark(
    session: AsyncSession, account_id: uuid.UUID
) -> UndeliverableMark | None:
    """The account's mark while its address is still the one the mark names, else `None`."""
    row = (
        await session.execute(
            select(
                EmailDeliverability.address,
                EmailDeliverability.reason,
                EmailDeliverability.marked_at,
            )
            .join(accounts, accounts.c.id == EmailDeliverability.account_id)
            .where(
                EmailDeliverability.account_id == account_id,
                accounts.c.email == EmailDeliverability.address,
            )
        )
    ).one_or_none()
    if row is None:
        return None
    return UndeliverableMark(address=row.address, reason=row.reason, marked_at=row.marked_at)


async def delete_marks_of_account(session: AsyncSession, account_id: uuid.UUID) -> None:
    """Delete the account's mark, which holds an address: the last step of its deletion (C08)."""
    await session.execute(
        delete(EmailDeliverability).where(EmailDeliverability.account_id == account_id)
    )
