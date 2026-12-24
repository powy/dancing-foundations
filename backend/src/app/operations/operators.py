"""The operator command: create an operator of the backoffice, who is invited (ADR-0116, BKO-R4)."""

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.operator import OperatorContext
from app.operations.result import CommandResult
from app.platform.operators.api import OperatorRole


async def create(  # noqa: PLR0913 - the command's own inputs
    engine: AsyncEngine,
    settings: Settings,
    context: OperatorContext,
    *,
    address: str,
    display_name: str,
    role: OperatorRole,
    language: str | None,
    dry_run: bool,
) -> CommandResult:
    """Write an invited operator, queue the email with the link and show the enrollment code once."""
    raise NotImplementedError
