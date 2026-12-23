"""The HTTP side of an idempotent creation: the header, its parsing and the answer to a claim.

A route that takes an `Idempotency-Key` declares `IdempotencyKeyHeader`, parses it with `parse_key`
before it opens its unit of work, claims the key inside it (`claim`, after the permission check)
and ends the request with `refusal_or_replay` unless the key is new (ADR-0068).
"""

import datetime as dt
import uuid
from typing import Annotated, assert_never

from fastapi import Header, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.current_session import NO_STORE
from app.core.problem_codes import (
    FIELD_INVALID_FORMAT,
    IDEMPOTENCY_KEY_IN_PROGRESS,
    IDEMPOTENCY_KEY_REUSED,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problems import FieldError, build_problem_response, problem
from app.core.request_id import current_request_id
from app.platform.idempotency.service import (
    Claimed,
    ClaimOutcome,
    InProgress,
    KeyReused,
    Replay,
    StoredResponse,
    claim,
    store_response,
)

IdempotencyKeyHeader = Annotated[
    str | None,
    Header(
        description="One UUID per action, sent again unchanged when the request is retried: the "
        "first response is returned and nothing is created twice. Optional; kept 24 hours.",
        alias="Idempotency-Key",
    ),
]


def parse_key(raw: str | None) -> uuid.UUID | None | Response:
    """The key as a UUID, nothing when none was sent, or the `422` for a value that is not one."""
    if raw is None:
        return None
    try:
        parsed = uuid.UUID(raw)
    except ValueError:
        parsed = None
    # Only the canonical written form: no braces, no `urn:`, no missing hyphens.
    if parsed is not None and str(parsed) == raw.lower():
        return parsed
    error = FieldError(
        location=("header", "Idempotency-Key"), code=FIELD_INVALID_FORMAT.code, params={}
    )
    return build_problem_response(
        VALIDATION_FAILED,
        NoParams(),
        errors=(error,),
        request_id=current_request_id.get(),
        headers=NO_STORE,
    )


def refusal_or_replay(outcome: ClaimOutcome) -> Response | None:
    """The response a claim that did not succeed ends the request with; nothing for a new key."""
    match outcome:
        case Claimed():
            return None
        case Replay():
            stored = outcome.response
            return JSONResponse(stored.body, status_code=stored.status_code, headers=stored.headers)
        case KeyReused():
            return problem(IDEMPOTENCY_KEY_REUSED, headers=NO_STORE)
        case InProgress():
            return problem(IDEMPOTENCY_KEY_IN_PROGRESS, headers=NO_STORE)
        case _:
            assert_never(outcome)


async def claim_if_keyed(
    session: AsyncSession,
    account_id: uuid.UUID,
    key: uuid.UUID | None,
    fingerprint: str,
    now: dt.datetime,
) -> Response | None:
    """Take the key in the caller's transaction; the response that ends the request, or `None`.

    Nothing happens without a key. Call it after the permission check, so a member removed since
    the first request cannot replay it (ADR-0068), and roll the transaction back (`RollBack`) on
    any refusal that follows, so a key is never left in progress.
    """
    if key is None:
        return None
    return refusal_or_replay(await claim(session, account_id, key, fingerprint, now))


async def keep_if_keyed(
    session: AsyncSession, account_id: uuid.UUID, key: uuid.UUID | None, response: StoredResponse
) -> None:
    """Keep the response under the key, in the transaction of the operation; nothing without one."""
    if key is not None:
        await store_response(session, account_id, key, response)
