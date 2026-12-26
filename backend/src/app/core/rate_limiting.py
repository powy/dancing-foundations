"""Count one attempt against quotas, commit, then decide (ADR-0085): what every limited route shares.

`count_quotas` opens a unit of work of its own, writes the counters, and commits when the block
ends, before it answers (rule 3): a refused attempt is counted. It never holds a connection while
the caller works. A store that fails, or a production with no secret, refuses the attempt with
`503` before anything is done, and the failure is logged (rule 9).

The quotas are built by the caller: the authentication routes by the package's `quotas_for` and
`email_change_quotas`, the invitations by `fingerprint_key` below. A key is a fingerprint, never an address or an email in
clear (ADR-0085, rule 5).
"""

import hashlib
import hmac
import logging
from collections.abc import Sequence

from fastapi import Request, Response
from foundation_auth.rate_limit import (
    Decision,
    Limited,
    PostgresRateLimitStore,
    Quota,
    RateLimiterUnavailableError,
    check_rate_limits,
)
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.problem_codes import SERVICE_UNAVAILABLE, TOO_MANY_REQUESTS
from app.core.problems import problem
from app.core.unit_of_work import engine_of, unit_of_work

logger = logging.getLogger(__name__)

NO_STORE = {"Cache-Control": "no-store"}


def fingerprint_key(secret: bytes, kind: str, *values: str) -> str:
    """The key of an operation's counter: an HMAC of the values, with the kind in clear.

    The parts are length-prefixed so `("ab", "c")` and `("a", "bc")` never meet.
    """
    message = b"".join(len(v.encode()).to_bytes(4, "big") + v.encode() for v in values)
    return f"{kind}:{hmac.new(secret, message, hashlib.sha256).hexdigest()}"


async def count_quotas(
    request: Request, operation_name: str, quotas: Sequence[Quota]
) -> Decision | Response:
    """Count one attempt against `quotas`; a decision, or the `503` of a limiter that is down."""
    settings: Settings = request.app.state.settings
    store = PostgresRateLimitStore(int(settings.rate_limit_timeout_seconds * 1000))
    try:
        async with unit_of_work(engine_of(request)) as session:
            return await check_rate_limits(session, store, quotas)
    except RateLimiterUnavailableError, SQLAlchemyError, OSError, TimeoutError:
        # Also a commit the database refuses, which raises when the block ends.
        logger.exception("the rate limiter is unavailable: refusing %s", operation_name)
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)


def too_many_requests(limited: Limited) -> Response:
    """The `429` of a limit, with the delay to the next window."""
    return problem(
        TOO_MANY_REQUESTS,
        headers={"Retry-After": str(limited.retry_after_seconds), **NO_STORE},
    )
