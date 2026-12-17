"""Claiming a key and storing the response (ADR-0068).

The claim, the operation and the response share the caller's one transaction. The key's row is
inserted under its primary key, so of two simultaneous requests the second waits for the first to
commit, then finds its response: the operation runs once (ADR-0069). A rollback takes the claim
with it, so a failed operation can be sent again. The caller checks the session and the membership
before it claims, so a stored response is never handed to someone who may no longer have it.

A key older than the window counts as absent whether or not the purge removed it (ADR-0079).
"""

import datetime as dt
import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.retention import IDEMPOTENCY_WINDOW
from app.platform.idempotency.models import COMPLETE, IN_PROGRESS, IdempotencyKey

# The headers of a response a replay repeats: nothing that could carry a credential.
REPLAYED_HEADERS = ("Location", "ETag", "Cache-Control")


@dataclass(frozen=True)
class Claimed:
    """The key is new: run the operation, then `store_response`."""


@dataclass(frozen=True)
class StoredResponse:
    """The status, the JSON body and the headers of a response worth sending again."""

    status_code: int
    body: Any
    headers: dict[str, str]


@dataclass(frozen=True)
class Replay:
    """The same request was answered before: send this response again, run nothing."""

    response: StoredResponse


@dataclass(frozen=True)
class KeyReused:
    """The key was used for another method, route or body: a client mistake."""


@dataclass(frozen=True)
class InProgress:
    """The first request with this key has not finished: try again shortly."""


ClaimOutcome = Claimed | Replay | KeyReused | InProgress


def fingerprint_of(method: str, route: str, body: Any) -> str:
    """A digest of what makes a request the same one: its method, its full route and its body.

    The body is the parsed one, written in a canonical form, so the order of its members and its
    spaces do not make a different request.
    """
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(f"{method}\n{route}\n{canonical}".encode()).hexdigest()


async def claim(
    session: AsyncSession,
    account_id: uuid.UUID,
    key: uuid.UUID,
    fingerprint: str,
    now: dt.datetime,
) -> ClaimOutcome:
    """Take the key for this request, or say what the earlier use of it was."""
    # An expired row is gone for the caller's purposes; the purge only keeps the table small. A
    # row still in progress is never removed here (ADR-0079).
    await session.execute(
        delete(IdempotencyKey).where(
            IdempotencyKey.account_id == account_id,
            IdempotencyKey.key == key,
            IdempotencyKey.state == COMPLETE,
            IdempotencyKey.created_at < now - IDEMPOTENCY_WINDOW,
        )
    )
    inserted = await session.scalar(
        insert(IdempotencyKey)
        .values(
            account_id=account_id,
            key=key,
            fingerprint=fingerprint,
            state=IN_PROGRESS,
            created_at=now,
        )
        .on_conflict_do_nothing()
        .returning(IdempotencyKey.key)
    )
    if inserted is not None:
        return Claimed()
    row = await session.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.account_id == account_id, IdempotencyKey.key == key
        )
    )
    if row is None:
        # Purged between the conflict and the read: the key is free again.
        return await claim(session, account_id, key, fingerprint, now)
    if row.fingerprint != fingerprint:
        return KeyReused()
    if row.state != COMPLETE or row.response_status is None:
        return InProgress()
    return Replay(
        StoredResponse(row.response_status, row.response_body, row.response_headers or {})
    )


async def store_response(
    session: AsyncSession, account_id: uuid.UUID, key: uuid.UUID, response: StoredResponse
) -> None:
    """Keep the response of the operation that took the key, in the same transaction."""
    status_code, body = response.status_code, response.body
    kept = {name: value for name, value in response.headers.items() if name in REPLAYED_HEADERS}
    await session.execute(
        update(IdempotencyKey)
        .where(
            IdempotencyKey.account_id == account_id,
            IdempotencyKey.key == key,
            IdempotencyKey.state == IN_PROGRESS,
        )
        .values(
            state=COMPLETE, response_status=status_code, response_body=body, response_headers=kept
        )
    )


async def delete_keys_of_account(session: AsyncSession, account_id: uuid.UUID) -> int:
    """Delete every key of an account, whatever its age: the stored responses may hold its data.

    Used by the account's deletion (C08); idempotent. Returns how many rows were deleted.
    """
    deleted = await session.execute(
        delete(IdempotencyKey)
        .where(IdempotencyKey.account_id == account_id)
        .returning(IdempotencyKey.key)
    )
    return len(deleted.all())
