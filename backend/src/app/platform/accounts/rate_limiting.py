"""The rate limiter of the account routes: count the attempt, commit, then decide (ADR-0085).

`count_attempt` opens a unit of work of its own, writes the counters, and commits when the block
ends, before it answers (rule 3): a refused attempt is counted, and so is a sign-in whose own
transaction is later canceled. The route calls it before any password hashing (rule 4). It never
holds a connection while the caller hashes.

The client address is the connection's: the server resolves a forwarding header only from the
proxies of `APP_TRUSTED_PROXY_ADDRESSES` (ADR-0087), so a header written by anyone else changes
nothing here (rule 6).
"""

import logging

from fastapi import Request, Response
from foundation_auth.rate_limit import (
    Decision,
    Limited,
    Operation,
    PostgresRateLimitStore,
    RateLimiterUnavailableError,
    check_rate_limits,
    quotas_for,
)
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.problem_codes import SERVICE_UNAVAILABLE, TOO_MANY_REQUESTS
from app.core.problems import problem
from app.core.unit_of_work import engine_of, unit_of_work

logger = logging.getLogger(__name__)

NO_STORE = {"Cache-Control": "no-store"}


async def count_attempt(
    request: Request, operation: Operation, identifier: str | None
) -> Decision | Response:
    """Count one attempt of `operation`; a decision, or the `503` of a limiter that is down.

    `identifier` is the submitted email, normalized, or `None` when it cannot be normalized. Nothing
    is decided from a failure: with the store failing, or with no secret in production, the
    attempt is refused before anything is hashed or sent, and the failure is logged (rule 9).
    """
    settings: Settings = request.app.state.settings
    secret = settings.rate_limit_secret_bytes()
    if secret is None:
        logger.error(
            "rate limiting needs APP_RATE_LIMIT_SECRET in production: refusing %s", operation
        )
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    quotas = quotas_for(
        operation,
        settings.rate_limit_policy(operation),
        secret,
        None if request.client is None else request.client.host,
        identifier,
    )
    store = PostgresRateLimitStore(int(settings.rate_limit_timeout_seconds * 1000))
    try:
        async with unit_of_work(engine_of(request)) as session:
            return await check_rate_limits(session, store, quotas)
    except RateLimiterUnavailableError, SQLAlchemyError, OSError, TimeoutError:
        # Also a commit the database refuses, which raises when the block ends.
        logger.exception("the rate limiter is unavailable: refusing %s", operation)
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)


def too_many_requests(limited: Limited) -> Response:
    """The `429` of a limit, with the delay to the next window."""
    return problem(
        TOO_MANY_REQUESTS,
        headers={"Retry-After": str(limited.retry_after_seconds), **NO_STORE},
    )
