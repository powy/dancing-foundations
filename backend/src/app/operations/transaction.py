"""One transaction for an operation, which a preview rolls back (ADR-0074, point 5)."""

from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.unit_of_work import RollBack, unit_of_work


async def run_operation[Result](
    engine: AsyncEngine,
    operation: Callable[[AsyncSession], Awaitable[Result]],
    *,
    dry_run: bool,
) -> Result:
    """Run `operation` in one unit of work; with `dry_run`, end it with a rollback.

    A preview shows what the service would decide at this moment, with every rule it applies
    for real, and writes nothing: the audit event and any job it queues go with the rollback.
    It does not promise the state at the real run, which the service checks again (ADR-0047).
    """
    async with unit_of_work(engine) as session:
        result = await operation(session)
        if dry_run:
            raise RollBack
    return result
