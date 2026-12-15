"""Liveness: the process is alive (ADR-0080)."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

router = APIRouter()


class Liveness(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["ok"]


# Nothing external is checked here: a probe that reached the database would restart every
# container in a loop during a database outage (ADR-0080).
@router.get("/healthz", operation_id="health_liveness")
async def get_liveness() -> Liveness:
    return Liveness(status="ok")
