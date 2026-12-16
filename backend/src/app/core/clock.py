"""The one place that reads the clock (ADR-0047, ADR-0063).

Call `utc_now()` at the edge (a route, a task) and pass the value down as an argument.
"""

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)  # noqa: TID251


def format_instant(instant: datetime) -> str:
    """An instant as the API writes it: RFC 3339, UTC, six fractional digits (ADR-0063)."""
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
