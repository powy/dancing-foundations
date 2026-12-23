"""The route a provider sends its events to: `POST /api/webhooks/{provider}` (ADR-0066).

There is no signed-in account: the signature is the authentication, so the route uses neither the
session nor the CSRF check (`session_guard.py` lets this prefix through). In order: the provider
must be known and have its secrets, the body is read raw under a size limit, the signature is
checked on those bytes, and only then is the body decoded. A valid, new event is stored with its
processing job in one transaction and answered `200` at once; a duplicate and an event type that
is not processed are answered `200` too, or the provider would send them again for ever.
"""

import json
import logging
from typing import Annotated

from fastapi import Path, Request, Response
from pydantic import BaseModel, ConfigDict

from app.core.clock import utc_now
from app.core.contract_route import api_router
from app.core.current_session import NO_STORE
from app.core.problem_codes import NOT_FOUND, PAYLOAD_TOO_LARGE, UNAUTHENTICATED
from app.core.problem_openapi import problem_responses
from app.core.problems import problem
from app.core.unit_of_work import engine_of, unit_of_work
from app.core.webhook_signature import SignatureRefused, verify
from app.platform.webhooks.providers import PROVIDERS
from app.platform.webhooks.service import store_and_queue

logger = logging.getLogger(__name__)

router = api_router()

WEBHOOK_PATH = "/api/webhooks"
# Providers send small events; a body above this is refused before it is read whole.
MAX_BODY_BYTES = 256 * 1024


class WebhookReceipt(BaseModel):
    """The answer to a delivery: it was received, whether or not it changed anything."""

    model_config = ConfigDict(frozen=True)

    received: bool = True


class _TooLarge(Exception):  # noqa: N818 - a signal inside this module, never an error response
    pass


async def _raw_body(request: Request) -> bytes:
    """The body as sent, cut off at the limit."""
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise _TooLarge
    received = bytearray()
    async for chunk in request.stream():
        received.extend(chunk)
        if len(received) > MAX_BODY_BYTES:
            raise _TooLarge
    return bytes(received)


def _event_type(body: bytes) -> str | None:
    """The `type` of a JSON object body, or `None` for anything else."""
    try:
        document = json.loads(body)
    except ValueError:
        return None
    event_type = document.get("type") if isinstance(document, dict) else None
    return event_type if isinstance(event_type, str) and event_type else None


@router.post(
    WEBHOOK_PATH + "/{provider}",
    operation_id="webhooks_receive",
    response_model=WebhookReceipt,
    responses={
        200: {"description": "The delivery was received."},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, PAYLOAD_TOO_LARGE),
    },
)
async def webhooks_receive(
    request: Request, provider: Annotated[str, Path(max_length=64)]
) -> WebhookReceipt | Response:
    known = PROVIDERS.get(provider)
    keys = () if known is None else known.keys(request.app.state.settings)
    if known is None or not keys:
        return problem(NOT_FOUND, headers=NO_STORE)
    try:
        body = await _raw_body(request)
    except _TooLarge:
        return problem(PAYLOAD_TOO_LARGE, headers=NO_STORE)
    verified = verify(keys, dict(request.headers), body, utc_now())
    if isinstance(verified, SignatureRefused):
        # No detail, in the log or in the answer: it would tell a forger what to fix.
        logger.warning("a webhook was refused: its signature is not valid (%s)", provider)
        return problem(UNAUTHENTICATED, headers=NO_STORE)
    event_type = _event_type(body)
    if event_type is None or event_type not in known.handled_types:
        logger.info("a webhook event of a type that is not processed was ignored (%s)", provider)
        return WebhookReceipt()
    try:
        payload = body.decode("utf-8")
    except UnicodeDecodeError:
        logger.info("a webhook event that is not UTF-8 was ignored (%s)", provider)
        return WebhookReceipt()
    async with unit_of_work(engine_of(request)) as session:
        await store_and_queue(
            session,
            provider=provider,
            delivery_id=verified.delivery_id,
            event_type=event_type,
            payload=payload,
        )
    return WebhookReceipt()
