"""The settings of an account: what they are, how a change merges into them, how they are stored.

C04 lists the settings and their defaults; ADR-0016 stores them as one JSONB document per
account, validated here, and ADR-0067 protects them with a version.

The stored document holds what the person set, not the defaults, so a default that changes
reaches whoever never chose a value. It is read keeping the settings this code does not declare
(a newer release may have written them) and written back with them. A request is strict: it
names only declared settings. A change is merged into the stored document recursively (ADR-0062),
the whole result is validated, then written with the version check, in one statement.
"""

import datetime as dt
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.platform.accounts.models import AccountSettingsRow

Theme = Literal["light", "dark", "system"]
LANGUAGE_FORMAT = r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$"
MAX_LANGUAGE_LENGTH = 35
MAX_TIME_ZONE_LENGTH = 64
# What an account that never saved anything has: no row, and this version.
FIRST_VERSION = 1


def _is_time_zone(name: str) -> str:
    if name not in available_timezones():
        message = "not an IANA time zone"
        raise ValueError(message)
    return name


Language = Annotated[str, Field(pattern=LANGUAGE_FORMAT, max_length=MAX_LANGUAGE_LENGTH)]
TimeZone = Annotated[str, Field(max_length=MAX_TIME_ZONE_LENGTH), AfterValidator(_is_time_zone)]


class AccountSettings(BaseModel):
    """The settings of C04, with their defaults; a stored setting this code does not know stays."""

    model_config = ConfigDict(frozen=True, extra="allow")

    theme: Theme = "system"
    # `None`: the browser's language (the interface chooses), then English.
    language: Language | None = None
    # `None`: the browser's time zone.
    time_zone: TimeZone | None = None
    product_emails: bool = False


class AccountSettingsChange(BaseModel):
    """A request to change settings: only the ones named, and only declared ones (ADR-0062).

    What is left out is not changed, which `model_fields_set` tells. A `null` clears an optional
    setting and is refused for a required one, since its type does not allow it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    theme: Theme = "system"
    language: Language | None = None
    time_zone: TimeZone | None = None
    product_emails: bool = False

    def named(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


def merge_document(stored: Mapping[str, Any], change: Mapping[str, Any]) -> dict[str, Any]:
    """The stored document with a change merged into it, recursively (RFC 7396); inputs untouched.

    A value that is an object is merged into the stored object under the same name; any other
    value, `null` included, replaces what was there.
    """
    merged = dict(stored)
    for name, value in change.items():
        current = merged.get(name)
        if isinstance(value, Mapping) and isinstance(current, Mapping):
            merged[name] = merge_document(current, value)
        else:
            merged[name] = value
    return merged


@dataclass(frozen=True)
class StoredSettings:
    """The document as stored, and its version."""

    version: int
    document: dict[str, Any]


@dataclass(frozen=True)
class SettingsSaved:
    """The change was written; this is the stored state after it."""

    version: int
    document: dict[str, Any]


@dataclass(frozen=True)
class SettingsVersionChanged:
    """The settings are no longer at the version the change started from: nothing was written."""


async def read_settings(session: AsyncSession, account_id: uuid.UUID) -> StoredSettings:
    """What is stored for the account, or the empty document at the first version."""
    row = (
        await session.execute(
            select(AccountSettingsRow.version, AccountSettingsRow.document).where(
                AccountSettingsRow.account_id == account_id
            )
        )
    ).one_or_none()
    if row is None:
        return StoredSettings(FIRST_VERSION, {})
    return StoredSettings(row.version, dict(row.document))


async def save_settings(
    session: AsyncSession,
    account_id: uuid.UUID,
    from_version: int,
    document: dict[str, Any],
    now: dt.datetime,
) -> SettingsSaved | SettingsVersionChanged:
    """Write the document if, and only if, the stored version is still `from_version`.

    The check is part of the statement: a row at another version is not touched, and the first
    write of an account with no row is an insert that does nothing when a row appeared since.
    """
    next_version = from_version + 1
    if from_version == FIRST_VERSION:
        inserted = await session.execute(
            insert(AccountSettingsRow)
            .values(account_id=account_id, version=next_version, document=document, updated_at=now)
            .on_conflict_do_nothing(index_elements=[AccountSettingsRow.account_id])
            .returning(AccountSettingsRow.version)
        )
        if inserted.scalar_one_or_none() is not None:
            return SettingsSaved(next_version, document)
    updated = await session.execute(
        update(AccountSettingsRow)
        .where(
            AccountSettingsRow.account_id == account_id, AccountSettingsRow.version == from_version
        )
        .values(version=next_version, document=document, updated_at=now)
        .returning(AccountSettingsRow.version)
    )
    if updated.scalar_one_or_none() is None:
        return SettingsVersionChanged()
    return SettingsSaved(next_version, document)
