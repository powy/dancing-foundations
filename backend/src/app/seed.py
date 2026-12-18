"""The seed command: `python -m app.seed` (C10, CTR-R21).

It creates a demo account, its personal organization and a few items, so a fresh clone shows a
working application after `mise run setup`. It writes through the application's own tables, as the
application role: the same rows a sign-up and the creation of items leave, minus the email link.

Running it again changes nothing: the account's address is unique, the insert that finds it taken
writes nothing more, and the items are written only with the account. Its password is public, so
the command refuses the `production` environment unless `--allow-production` is given, for a public
demo environment (C10). Exit code 0 when the data is there, 1 on a refusal, 2 on a wrong argument.
"""

import argparse
import asyncio
import datetime as dt
import json
import logging
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from foundation_auth.emails import normalize_email
from foundation_auth.passwords import hash_password
from foundation_auth.sign_up import ACTIVE, LOCAL_ISSUER
from foundation_auth.tables import accounts, credentials, sign_in_methods
from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.clock import utc_now
from app.core.config import Environment, Settings, load_settings
from app.core.database import DatabaseNotConfiguredError, create_database_engine
from app.core.identifiers import new_identifier
from app.core.logs import configure_logging
from app.core.unit_of_work import unit_of_work
from app.features.items.service import NewItem, create_item
from app.platform.accounts.api import create_profile, record_acceptance
from app.platform.organizations.api import create_personal_organization

logger = logging.getLogger(__name__)

DEMO_ADDRESS = "demo@example.org"
# Public on purpose, like the address: it opens a development database and a demo environment.
DEMO_PASSWORD = "demo-passphrase-2026"  # noqa: S105 - a published demo value, not a secret
REFUSED_EXIT_CODE = 1

# (title, description): a few lines that show the list, the sort and an empty description.
DEMO_ITEMS: tuple[tuple[str, str | None], ...] = (
    ("Welcome to the demo", "This item was created by the seed command."),
    ("Try editing me", "Change the title, then reload the list."),
    ("An item without a description", None),
    ("Apples", "Sorting by title puts this one first."),
)


class SeedResult(StrEnum):
    CREATED = "created"
    ALREADY_THERE = "already_there"


@dataclass(frozen=True)
class SeedOutcome:
    """What the command did, and the sign-in a person uses afterwards."""

    result: SeedResult
    address: str
    password: str


def demo_items(
    organization_id: uuid.UUID, account_id: uuid.UUID, now: dt.datetime
) -> list[NewItem]:
    """The demo items, a minute apart, the first one the oldest, so every sort has a visible effect."""
    return [
        NewItem(
            organization_id=organization_id,
            created_by=account_id,
            title=title,
            description=description,
            created_at=now - dt.timedelta(minutes=len(DEMO_ITEMS) - position),
        )
        for position, (title, description) in enumerate(DEMO_ITEMS)
    ]


def refusal(settings: Settings, allow_production: bool) -> str | None:
    """Why the command must not run with these settings, or `None`."""
    if settings.environment is Environment.PRODUCTION and not allow_production:
        return "the demo password is public: pass --allow-production to seed a production database"
    return None


async def account_exists(engine: AsyncEngine, address: str) -> bool:
    async with unit_of_work(engine) as session:
        found = await session.scalar(select(accounts.c.id).where(accounts.c.email == address))
    return found is not None


async def seed(engine: AsyncEngine, settings: Settings, now: dt.datetime) -> SeedOutcome:
    """Write the demo data when the demo account is missing; otherwise write nothing."""
    address = normalize_email(DEMO_ADDRESS)
    assert address is not None  # noqa: S101 - the constant above is a valid address
    outcome = SeedOutcome(SeedResult.ALREADY_THERE, address, DEMO_PASSWORD)
    # Read first, so a second run costs no hash: the hash is computed with no transaction open.
    if await account_exists(engine, address):
        return outcome
    password_hash = await asyncio.to_thread(
        hash_password, settings.argon2_parameters(), DEMO_PASSWORD
    )

    account_id = new_identifier()
    method_id = new_identifier()
    async with unit_of_work(engine) as session:
        # The unique address is the guard against two runs at once: the loser inserts nothing.
        inserted = await session.scalar(
            pg_insert(accounts)
            .values(
                id=account_id,
                status=ACTIVE,
                email=address,
                email_verified_at=now,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing()
            .returning(accounts.c.id)
        )
        if inserted is None:
            return outcome
        await session.execute(
            insert(sign_in_methods).values(
                id=method_id, account_id=account_id, issuer=LOCAL_ISSUER, subject=str(account_id)
            )
        )
        await session.execute(
            insert(credentials).values(sign_in_method_id=method_id, password_hash=password_hash)
        )
        await record_acceptance(session, account_id, settings.terms_version, now)
        await create_profile(session, account_id, now)
        organization_id = await create_personal_organization(session, account_id, now)
        for item in demo_items(organization_id, account_id, now):
            await create_item(session, item)
    return SeedOutcome(SeedResult.CREATED, address, DEMO_PASSWORD)


def report_text(outcome: SeedOutcome) -> str:
    verb = "created" if outcome.result is SeedResult.CREATED else "already there"
    return f"demo data {verb}: sign in as {outcome.address} with the password {outcome.password}"


def parse_arguments(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.seed",
        description="Create the demo account, its personal organization and a few items.",
    )
    parser.add_argument(
        "--allow-production",
        action="store_true",
        help="seed a production database, for a public demo environment",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    return parser.parse_args(arguments)


async def run(settings: Settings, as_json: bool) -> None:
    engine = create_database_engine(settings)
    try:
        outcome = await seed(engine, settings, utc_now())
    finally:
        await engine.dispose()
    if as_json:
        document = {
            "result": outcome.result.value,
            "email": outcome.address,
            "password": outcome.password,
        }
        sys.stdout.write(json.dumps(document) + "\n")
    else:
        sys.stdout.write(report_text(outcome) + "\n")


def main(arguments: Sequence[str] | None = None) -> None:
    parsed = parse_arguments(arguments)
    settings = load_settings()
    configure_logging(settings.log_level)
    reason = refusal(settings, parsed.allow_production)
    if reason is not None:
        logger.error("the seed refuses to run: %s", reason)
        sys.exit(REFUSED_EXIT_CODE)
    try:
        asyncio.run(run(settings, parsed.json))
    except DatabaseNotConfiguredError as error:
        logger.error("the seed refuses to run: %s", error)  # noqa: TRY400
        sys.exit(REFUSED_EXIT_CODE)


if __name__ == "__main__":
    main()
