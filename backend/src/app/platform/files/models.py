"""The `files` table: what the application knows of a stored object (ADR-0055, ADR-0059).

A file is a row here and an object in storage (`core/storage/`). The row is written first, in
state `pending`, with the key the server made; the content is streamed next, outside any
transaction; the row becomes `ready` with the real size, type and hash. Only a `ready` row is
visible to the application. Deleting marks the row `deleting` first and a task removes the
object afterward. What a `ready` row says about its object never changes (ADR-0058).
"""

import datetime as dt
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

PENDING = "pending"
READY = "ready"
DELETING = "deleting"

# The purpose of a file that belongs to an organization. Any other purpose is an account file
# (the data export of C08; a project may add `avatar`), stored under the account's personal
# organization with `account_id` set (ADR-0055).
ATTACHMENT = "attachment"
# The data export of an account (C08): an account file, `pending` while it is generated.
EXPORT = "export"

DISPLAY_NAME_MAX_LENGTH = 255

# The key of a file is made from its identifiers, never from its name (ADR-0055): the database
# refuses a row whose key is another.
STORAGE_KEY_RULE = (
    "(account_id IS NULL AND storage_key = 'org/' || organization_id::text || '/' || id::text)"
    " OR (account_id IS NOT NULL AND storage_key = 'account/' || account_id::text || '/' || id::text)"
)


def storage_key_of(
    file_id: uuid.UUID, organization_id: uuid.UUID, account_id: uuid.UUID | None
) -> str:
    """The key of a file's object: `org/{organization_id}/{file_id}` or `account/{account_id}/{file_id}`."""
    if account_id is None:
        return f"org/{organization_id}/{file_id}"
    return f"account/{account_id}/{file_id}"


class File(Base):
    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint(f"state IN ('{PENDING}', '{READY}', '{DELETING}')", name="state_known"),
        CheckConstraint("purpose ~ '^[a-z][a-z_]*$'", name="purpose_format"),
        # An attachment has no account, an account file always has one (ADR-0055).
        CheckConstraint(
            f"(purpose = '{ATTACHMENT}') = (account_id IS NULL)", name="purpose_account"
        ),
        CheckConstraint(STORAGE_KEY_RULE, name="storage_key_from_owner"),
        CheckConstraint(
            f"char_length(display_name) BETWEEN 1 AND {DISPLAY_NAME_MAX_LENGTH}",
            name="display_name_length",
        ),
        CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="size_not_negative"),
        CheckConstraint(
            "announced_size_bytes IS NULL OR announced_size_bytes >= 0",
            name="announced_size_not_negative",
        ),
        # The hash is empty until computed: for a direct upload a task fills it in (ADR-0058).
        CheckConstraint(
            "content_hash IS NULL OR content_hash ~ '^[0-9a-f]{64}$'",
            name="content_hash_sha256_hex",
        ),
        # Nothing is known of the content before it is stored; a ready file has its size and type.
        CheckConstraint(
            f"state <> '{PENDING}' OR (size_bytes IS NULL AND detected_type IS NULL"
            " AND content_hash IS NULL)",
            name="pending_has_no_content",
        ),
        CheckConstraint(
            f"state <> '{READY}' OR (size_bytes IS NOT NULL AND detected_type IS NOT NULL)",
            name="ready_has_size_and_type",
        ),
        CheckConstraint(
            "upload_policy IS NULL OR upload_policy ~ '^[a-z][a-z_]*$'", name="upload_policy_format"
        ),
        UniqueConstraint("storage_key"),
        # The convention of ADR-0044: a table that refers to files does so with the organization.
        UniqueConstraint("organization_id", "id"),
        # The cleanup of stale `pending` rows and the deferred deletions look up by state and age.
        Index(None, "state", "created_at"),
        Index(None, "account_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    purpose: Mapped[str] = mapped_column(Text)
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("accounts.id"))
    storage_key: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    # The use the upload was announced for: its limits and mode come from this server policy.
    upload_policy: Mapped[str | None] = mapped_column(Text)
    # What the upload said it would weigh: it counts against the organization's storage quota while
    # the file is `pending`, and nothing trusts it once the real size is known (ADR-0055).
    announced_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    upload_started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    detected_type: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    content_hash: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, server_default=PENDING)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
