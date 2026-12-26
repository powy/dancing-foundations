"""The rate limiter of the account routes: count the attempt, commit, then decide (ADR-0085).

`count_attempt` opens a unit of work of its own, writes the counters, and commits when the block
ends, before it answers (rule 3): a refused attempt is counted, and so is a sign-in whose own
transaction is later canceled. The route calls it before any password hashing (rule 4). It never
holds a connection while the caller hashes. `count_email_change` does the same for an email change
request, which is counted per account and per new address, not per client address.

The client address is the connection's: the server resolves a forwarding header only from the
proxies of `APP_TRUSTED_PROXY_ADDRESSES` (ADR-0087), so a header written by anyone else changes
nothing here (rule 6).
"""

import logging
import uuid

from fastapi import Request, Response
from foundation_auth.rate_limit import (
    ClientOperation,
    Decision,
    Operation,
    email_change_quotas,
    quotas_for,
)

from app.core.config import Settings
from app.core.problem_codes import SERVICE_UNAVAILABLE
from app.core.problems import problem
from app.core.rate_limiting import NO_STORE, count_quotas, too_many_requests

__all__ = ["count_attempt", "count_email_change", "too_many_requests"]

logger = logging.getLogger(__name__)


async def count_attempt(
    request: Request, operation: ClientOperation, identifier: str | None
) -> Decision | Response:
    """Count one attempt of `operation`; a decision, or the `503` of a limiter that is down.

    `identifier` is the submitted email, normalized, or `None` when it cannot be normalized; for a
    re-authentication or the request of its code, the identifier of the session's account. Nothing
    is decided from a failure: with the store failing, or with no secret in production, the
    attempt is refused before anything is hashed or sent, and the failure is logged (rule 9).
    """
    settings: Settings = request.app.state.settings
    secret = settings.rate_limit_secret_bytes()
    if secret is None:
        return _refuse_without_secret(operation)
    quotas = quotas_for(
        operation,
        settings.rate_limit_policy(operation),
        secret,
        None if request.client is None else request.client.host,
        identifier,
    )
    return await count_quotas(request, operation, quotas)


async def count_email_change(
    request: Request, account_id: uuid.UUID, new_address: str
) -> Decision | Response:
    """Count one email change request, per account then per new address, as `count_attempt` does.

    `new_address` is the address asked for, normalized, whether or not an account has it.
    """
    settings: Settings = request.app.state.settings
    secret = settings.rate_limit_secret_bytes()
    if secret is None:
        return _refuse_without_secret(Operation.EMAIL_CHANGE)
    quotas = email_change_quotas(
        settings.email_change_rate_limit_policy(), secret, str(account_id), new_address
    )
    return await count_quotas(request, Operation.EMAIL_CHANGE, quotas)


def _refuse_without_secret(operation: Operation) -> Response:
    logger.error("rate limiting needs APP_RATE_LIMIT_SECRET in production: refusing %s", operation)
    return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
