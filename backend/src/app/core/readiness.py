"""Readiness: the process can receive traffic (ADR-0080).

`/readyz` answers 200 when the database answers within a short timeout and the process is not
shutting down, 503 otherwise. It never says why in its body: the probe reads the status, and
an error detail would publish the state of the infrastructure.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Literal

from fastapi import Request, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.contract_route import api_router

logger = logging.getLogger(__name__)

router = api_router()


@dataclass
class ShutdownFlag:
    """Set once, when the process starts to stop; the shutdown sequence sets it (ADR-0080)."""

    shutting_down: bool = field(default=False)

    def begin(self) -> None:
        self.shutting_down = True


class Readiness(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["ready", "not_ready"]


async def database_answers(engine: AsyncEngine, timeout_seconds: float) -> bool:
    """Return whether `SELECT 1` answers in time; a slow database must not hang the probe."""
    try:
        async with asyncio.timeout(timeout_seconds), engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except (TimeoutError, SQLAlchemyError, OSError) as error:
        # The class only: the message may carry connection details.
        logger.warning("readiness: the database did not answer (%s)", type(error).__name__)
        return False
    return True


@router.get(
    "/readyz",
    operation_id="health_readiness",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": Readiness}},
)
async def get_readiness(request: Request, response: Response) -> Readiness:
    flag: ShutdownFlag = request.app.state.shutdown_flag
    engine: AsyncEngine = request.app.state.engine
    settings = request.app.state.settings
    ready = not flag.shutting_down and await database_answers(
        engine, settings.readiness_timeout_seconds
    )
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return Readiness(status="ready" if ready else "not_ready")
