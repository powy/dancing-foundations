"""The limits on an operator's attempts at a password and at a second factor (BKO-R8, BKO-D46,
BKO-D47).

The `*_quotas` functions say what an attempt counts against. The `refuse_*` functions
count it, in a transaction of its own that is committed before anything is checked (ADR-0085,
rules 3 and 4).
The keys are the operators' own: the public sign-in shares none.
"""

import logging
import uuid
from dataclasses import dataclass, field
from typing import assert_never

from fastapi import Request, Response
from foundation_auth.rate_limit import Allowed, Limited, Quota, Scope, client_network

from app.core.config import Settings
from app.core.problem_codes import SERVICE_UNAVAILABLE
from app.core.problems import problem
from app.core.rate_limiting import NO_STORE, count_quotas, fingerprint_key, too_many_requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AttemptLimits:
    """The attempts allowed in a window, and the secret of the counters' keys."""

    secret: bytes = field(repr=False)
    window_seconds: int
    attempt_max: int
    address_max: int


def password_quotas(
    limits: AttemptLimits, client_address: str | None, address: str | None
) -> tuple[Quota, ...]:
    """The client address first: over its limit no other counter is written (ADR-0085, rule 7).

    `address` is the submitted email, normalized, whether or not an operator has it; `None` when it
    is no address."""
    from_client = Quota(
        fingerprint_key(limits.secret, "operator-password-address", client_network(client_address)),
        Scope.ADDRESS,
        limits.address_max,
        limits.window_seconds,
    )
    if address is None:
        return (from_client,)
    return (from_client, _attempt_quota(limits, "operator-password", address))


def second_factor_quotas(limits: AttemptLimits, operator_id: uuid.UUID) -> tuple[Quota, ...]:
    """One counter for every kind of code, and for every pending sign-in of the operator."""
    return (_attempt_quota(limits, "operator-second-factor", str(operator_id)),)


def fresh_proof_quotas(limits: AttemptLimits, operator_id: uuid.UUID) -> tuple[Quota, ...]:
    """Apart from the sign-in's codes, and one for every session of the operator (BKO-D47)."""
    return (_attempt_quota(limits, "operator-fresh-proof", str(operator_id)),)


def _attempt_quota(limits: AttemptLimits, kind: str, value: str) -> Quota:
    return Quota(
        fingerprint_key(limits.secret, kind, value),
        Scope.IDENTIFIER,
        limits.attempt_max,
        limits.window_seconds,
    )


async def refuse_password_attempt(request: Request, address: str | None) -> Response | None:
    """Count one attempt at a password; the answer that refuses it, or `None` to go on."""
    limits = _limits_of(request)
    if limits is None:
        return _unavailable()
    client_address = None if request.client is None else request.client.host
    return await _refuse_over_limit(request, password_quotas(limits, client_address, address))


async def refuse_second_factor_attempt(request: Request, operator_id: uuid.UUID) -> Response | None:
    """Count one attempt at a second factor; the answer that refuses it, or `None` to go on."""
    limits = _limits_of(request)
    if limits is None:
        return _unavailable()
    return await _refuse_over_limit(request, second_factor_quotas(limits, operator_id))


async def refuse_fresh_proof_attempt(request: Request, operator_id: uuid.UUID) -> Response | None:
    """Count one attempt at a fresh proof; the answer that refuses it, or `None` to go on."""
    limits = _limits_of(request)
    if limits is None:
        return _unavailable()
    return await _refuse_over_limit(request, fresh_proof_quotas(limits, operator_id))


def _limits_of(request: Request) -> AttemptLimits | None:
    """The limits of the settings, or `None` in a production that has no secret."""
    settings: Settings = request.app.state.settings
    secret = settings.rate_limit_secret_bytes()
    if secret is None:
        return None
    return AttemptLimits(
        secret=secret,
        window_seconds=settings.rate_limit_operator_window_seconds,
        attempt_max=settings.rate_limit_operator_attempt_max,
        address_max=settings.rate_limit_operator_address_max,
    )


def _unavailable() -> Response:
    logger.error(
        "rate limiting needs APP_RATE_LIMIT_SECRET in production: refusing an operator's attempt"
    )
    return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)


async def _refuse_over_limit(request: Request, quotas: tuple[Quota, ...]) -> Response | None:
    """The `429` of a limit, the `503` of a limiter that is down, or `None`."""
    decision = await count_quotas(request, "an operator's attempt", quotas)
    match decision:
        case Response():
            return decision
        case Limited():
            return too_many_requests(decision)
        case Allowed():
            return None
        case _:
            assert_never(decision)
