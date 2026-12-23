"""The providers whose webhooks this application receives (ADR-0066).

A provider is its name in the route, where its signing keys come from, the event types it
processes and the function that applies an event. A route answers `404` for a name not listed
here and for a provider whose keys are not configured: the route is off without a secret.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.platform.email.api import HANDLED_DELIVERY_EVENTS, apply_delivery_event

RESEND = "resend"


@dataclass(frozen=True)
class Provider:
    keys: Callable[[Settings], tuple[bytes, ...]]
    handled_types: frozenset[str]
    # Applies the raw content of one event on the session; idempotent (ADR-0052).
    apply: Callable[[AsyncSession, str], Awaitable[None]]


PROVIDERS: dict[str, Provider] = {
    RESEND: Provider(
        keys=lambda settings: settings.email_resend_webhook_secret_keys(),
        handled_types=HANDLED_DELIVERY_EVENTS,
        apply=apply_delivery_event,
    ),
}
