"""Rate limiting of the authentication operations (ADR-0085); `Operation` lists them.

Counters live in the `rate_limit_counters` table, so every copy of the application shares them.
The module has two halves. The decisions are pure: which keys an attempt counts against, the
fingerprint of a value, the client's network, the answer for the counts a store returned. The
store is the one atomic statement, behind the small `RateLimitStore` interface of ADR-0072, so a
project with heavy traffic can move the counters to another store without touching the callers.

`check_rate_limits` takes the session of the caller's transaction and never commits: the caller
runs it in a unit of work of its own, commits, and only then refuses (rule 3), so the refusal can
never be sent while the count is lost. It runs before any password hashing (rule 4).

The keys are private to a backend (ADR-0122): they are fingerprints, never an address or an email
in clear, and nothing but this module reads them.
"""

import hashlib
import hmac
import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final, Literal, Protocol

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

if TYPE_CHECKING:
    # Only for the annotations: the decisions of this module run, and are tested, with no
    # asynchronous driver installed.
    from sqlalchemy.ext.asyncio import AsyncSession

# A client with no known address is counted as one source: the limit then holds for all of them,
# which is the cautious reading.
UNKNOWN_CLIENT: Final = "unknown"
# An IPv6 client commonly controls its whole /64 prefix (ADR-0085, rule 5).
IPV6_PREFIX_BITS: Final = 64


class Operation(StrEnum):
    """What is limited. Every key carries it, so one operation never uses another's quota."""

    SIGN_IN = "sign_in"
    SIGN_UP = "sign_up"
    PASSWORD_RESET = "password_reset"  # noqa: S105 - the name of an operation, not a password
    REAUTHENTICATION_CODE = "reauthentication_code"
    REAUTHENTICATE = "reauthenticate"
    EMAIL_CHANGE = "email_change"


# The operations counted per client address, with a `Policy`. An email change is counted per account
# instead: it has an `EmailChangePolicy`.
ClientOperation = Literal[
    Operation.SIGN_IN,
    Operation.SIGN_UP,
    Operation.PASSWORD_RESET,
    Operation.REAUTHENTICATION_CODE,
    Operation.REAUTHENTICATE,
]


class Scope(StrEnum):
    """What a key stands for."""

    # The client address, counted first.
    ADDRESS = "address"
    # The account that asks, when it is counted first in place of the client address.
    ACCOUNT = "account"
    # The submitted email or, after the client address of a re-authentication, the account.
    IDENTIFIER = "identifier"
    PAIR = "pair"


# The source of the attempt, counted first: over its limit no other row is written, so one source
# makes a bounded number of rows (rule 7).
SOURCE_SCOPES: Final = frozenset({Scope.ADDRESS, Scope.ACCOUNT})


@dataclass(frozen=True)
class Policy:
    """The limits of one operation: attempts allowed per fixed window, per kind of key.

    `pair_max` is `None` for an operation that has no pair: sign-up and reset take the email
    alone (and only their address limit answers `429`), a re-authentication and the
    request of its code the account of the session alone.
    """

    window_seconds: int
    address_max: int
    identifier_max: int
    pair_max: int | None = None


@dataclass(frozen=True)
class EmailChangePolicy:
    """The limits of the email change requests: per account, and per new address asked for.

    Over `account_max` a request is refused; over `email_max` it gets the usual neutral answer and
    nothing is sent (rule 8).
    """

    window_seconds: int
    account_max: int
    email_max: int


@dataclass(frozen=True)
class Quota:
    """One key an attempt counts against, and what it may count up to in its window."""

    key: str
    scope: Scope
    max_attempts: int
    window_seconds: int


@dataclass(frozen=True)
class Consumption:
    """What the store answers for one attempt: the count after it, and the wait for the window."""

    count: int
    retry_after_seconds: int


@dataclass(frozen=True)
class Allowed:
    pass


@dataclass(frozen=True)
class Limited:
    """The attempt is over the limit of `scope`; the next window opens in `retry_after_seconds`."""

    scope: Scope
    retry_after_seconds: int


Decision = Allowed | Limited


class RateLimiterUnavailableError(Exception):
    """The store failed or timed out. No excess was established: the caller refuses with `503`."""


class RateLimitStore(Protocol):
    """Consume one unit of a quota (ADR-0085, rule 1; ADR-0072's third port)."""

    async def consume(
        self, session: AsyncSession, key: str, window_seconds: int
    ) -> Consumption: ...


def client_network(address: str | None) -> str:
    """The network a client is counted as: an IPv4 address itself, an IPv6 one by its /64.

    An address that is not one counts as `unknown`. An IPv4-mapped IPv6 address (`::ffff:a.b.c.d`)
    is the IPv4 address it carries.
    """
    if address is None:
        return UNKNOWN_CLIENT
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return UNKNOWN_CLIENT
    if isinstance(parsed, ipaddress.IPv6Address):
        if parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        return str(ipaddress.ip_network((parsed, IPV6_PREFIX_BITS), strict=False))
    return str(parsed)


def fingerprint(secret: bytes, operation: Operation, scope: Scope, *values: str) -> str:
    """The key of a value: an HMAC with the server's secret, never the value itself.

    A plain hash of an email address can be found again by trying candidates (ADR-0085, rule 5).
    The parts are length-prefixed so `("ab", "c")` and `("a", "bc")` never meet.
    """
    message = b"".join(len(v.encode()).to_bytes(4, "big") + v.encode() for v in values)
    digest = hmac.new(secret, message, hashlib.sha256).hexdigest()
    return f"{operation.value}:{scope.value}:{digest}"


def quotas_for(  # noqa: PLR0913 - the parts of one attempt, each needed
    operation: ClientOperation,
    policy: Policy,
    secret: bytes,
    client_address: str | None,
    identifier: str | None,
) -> tuple[Quota, ...]:
    """The keys an attempt counts against, the address first, the others in key order.

    `identifier` is the submitted email, normalized, whether or not an account has it; `None` when
    the request holds none that can be normalized (the limiter then counts the address alone).
    For a re-authentication it is the identifier of the session's account.
    The address comes first so that, over its limit, an attempt writes no other row (rule 7);
    the others are sorted so two attempts never take the same rows in different orders (rule 3).
    """
    network = client_network(client_address)
    address = Quota(
        fingerprint(secret, operation, Scope.ADDRESS, network),
        Scope.ADDRESS,
        policy.address_max,
        policy.window_seconds,
    )
    others: list[Quota] = []
    if identifier is not None:
        others.append(
            Quota(
                fingerprint(secret, operation, Scope.IDENTIFIER, identifier),
                Scope.IDENTIFIER,
                policy.identifier_max,
                policy.window_seconds,
            )
        )
        if policy.pair_max is not None:
            others.append(
                Quota(
                    fingerprint(secret, operation, Scope.PAIR, network, identifier),
                    Scope.PAIR,
                    policy.pair_max,
                    policy.window_seconds,
                )
            )
    return (address, *sorted(others, key=lambda quota: quota.key))


def email_change_quotas(
    policy: EmailChangePolicy, secret: bytes, account_id: str, new_address: str
) -> tuple[Quota, ...]:
    """The keys an email change request counts against: the account that asks, then the new address.

    `new_address` is normalized, whether or not an account has it. Requests from several accounts
    for one address share its count, so together they cannot fill a mailbox that is not theirs.
    """
    operation = Operation.EMAIL_CHANGE
    return (
        Quota(
            fingerprint(secret, operation, Scope.ACCOUNT, account_id),
            Scope.ACCOUNT,
            policy.account_max,
            policy.window_seconds,
        ),
        Quota(
            fingerprint(secret, operation, Scope.IDENTIFIER, new_address),
            Scope.IDENTIFIER,
            policy.email_max,
            policy.window_seconds,
        ),
    )


def decide(quota: Quota, consumption: Consumption) -> Decision:
    """The decision for one counted attempt: the limit itself is allowed, the next one is not."""
    if consumption.count <= quota.max_attempts:
        return Allowed()
    return Limited(scope=quota.scope, retry_after_seconds=consumption.retry_after_seconds)


def most_restrictive(decisions: Sequence[Limited]) -> Limited:
    """Of several limits an attempt is over, the one that lifts last: the delay that is true."""
    return max(decisions, key=lambda limited: limited.retry_after_seconds)


async def check_rate_limits(
    session: AsyncSession, store: RateLimitStore, quotas: Sequence[Quota]
) -> Decision:
    """Count one attempt against its quotas and say whether it may go on.

    Every attempt that reaches here is counted, those that will succeed and those that are
    refused. Over the limit of the source (the client address, or the account of an email change),
    the other keys are not touched. A store that fails raises
    `RateLimiterUnavailableError`; nothing is decided from a failure.
    """
    limited: list[Limited] = []
    for quota in quotas:
        try:
            consumption = await store.consume(session, quota.key, quota.window_seconds)
        except (SQLAlchemyError, OSError, TimeoutError) as error:
            raise RateLimiterUnavailableError from error
        decision = decide(quota, consumption)
        if isinstance(decision, Limited):
            if quota.scope in SOURCE_SCOPES:
                return decision
            limited.append(decision)
    return most_restrictive(limited) if limited else Allowed()


# One statement: the window is cut from the database's clock (ADR-0085, rule 2), the row is
# inserted or counted up, and the answer carries the count and the seconds to the window's end.
_CONSUME = text(
    """
    WITH bounds AS (
        SELECT
            to_timestamp(floor(extract(epoch FROM clock_timestamp()) / :window) * :window)
                AS window_start
    ), counted AS (
        INSERT INTO rate_limit_counters (key, window_start, window_end, count)
        SELECT :key, window_start, window_start + make_interval(secs => :window), 1 FROM bounds
        ON CONFLICT (key, window_start)
        DO UPDATE SET count = rate_limit_counters.count + 1
        RETURNING count, window_end
    )
    SELECT count AS attempts,
           greatest(1, ceil(extract(epoch FROM window_end - clock_timestamp())))::integer
               AS retry_after
    FROM counted
    """
)


class PostgresRateLimitStore:
    """The counters in PostgreSQL, the default store of the package.

    The statement and the wait for a lock both have a short timeout, set for the transaction
    only, so waiting connections never pile up behind the limiter (ADR-0085, rule 9).
    """

    def __init__(self, timeout_ms: int) -> None:
        self._timeout_ms = timeout_ms

    async def consume(self, session: AsyncSession, key: str, window_seconds: int) -> Consumption:
        await session.execute(
            text(
                "SELECT set_config('statement_timeout', :ms, true), "
                "set_config('lock_timeout', :ms, true)"
            ),
            {"ms": str(self._timeout_ms)},
        )
        row = (await session.execute(_CONSUME, {"key": key, "window": window_seconds})).one()
        return Consumption(count=int(row.attempts), retry_after_seconds=int(row.retry_after))
