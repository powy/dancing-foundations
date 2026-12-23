"""The organization command: show the members and owners of one organization (ADR-0074)."""

import uuid

from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.unit_of_work import unit_of_work
from app.operations.result import DONE_EXIT_CODE, CommandResult, instant_text, refused
from app.platform.organizations.api import organization_with_members


async def members(engine: AsyncEngine, organization_id: uuid.UUID) -> CommandResult:
    """Every member with the role and the status of their account; owners come first."""
    async with unit_of_work(engine) as session:
        found = await organization_with_members(session, organization_id)
    if found is None:
        return refused("no such organization")
    owners = sum(1 for member in found.members if member.role == "owner")
    lines = [
        f"organization {found.id}  {'personal' if found.is_personal else 'team'}  "
        f"{len(found.members)} members, {owners} owners",
        *(
            f"  {member.role:<6}  {member.account_id}  {member.account_status}  "
            f"{member.masked_email}  since {instant_text(member.since)}"
            for member in found.members
        ),
    ]
    document = {
        "ok": True,
        "organization": {
            "id": found.id,
            "is_personal": found.is_personal,
            "members": [
                {
                    "account_id": member.account_id,
                    "role": member.role,
                    "account_status": member.account_status,
                    "email": member.masked_email,
                    "since": member.since,
                }
                for member in found.members
            ],
        },
    }
    return CommandResult(DONE_EXIT_CODE, document, tuple(lines))
