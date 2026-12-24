"""The two-step upload and the download of a file (ADR-0058, ADR-0059).

Each function is one request: it opens units of work only for the database and calls storage
between them, never inside one (ADR-0009). A permission is asked again in each unit that writes,
with the role read afresh (ADR-0045, ADR-0047). A refusal the caller handles on purpose is a
returned outcome, a failure of storage or of the database is raised (ADR-0091).

- `start_upload`: checks the announced size and type against the use's policy and the size against
  what the organization may still store (ADR-0055), writes the `pending` row with the policy's
  name, and says where to send the bytes.
- `receive_content`, API mode: streams the body to the file's final key, cut as soon as it is
  too long or of a type the policy does not allow, and publishes the row in the same request.
- `complete_upload`: the third step, always allowed. Harmless for a file that is already
  `ready`; in direct mode it copies the staging object to the final key, which no signed URL ever
  pointed to, checks that copy, and only then publishes the row.
- Publishing, in both modes, checks the real size against the organization's quota again.
- `open_download`: the permission is checked, then the object is read with no transaction open.
"""

import datetime as dt
import logging
import uuid
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.storage import FileNotFoundInStorage, FileStorage
from app.core.unit_of_work import unit_of_work
from app.platform.files.content_type import HEAD_SIZE, detect_type
from app.platform.files.models import ATTACHMENT, PENDING, READY, File
from app.platform.files.policies import UploadPolicy
from app.platform.files.quota import (
    StorageLimits,
    StorageQuotaReached,
    TooManyPendingUploads,
    refusal_of_new_upload,
    refusal_of_publication,
)
from app.platform.files.service import (
    FileNotInState,
    abandon_upload,
    claim_upload,
    create_pending,
    mark_ready,
    read_file,
    read_latest_account_file,
    read_storage_use,
)
from app.platform.files.upload_stream import (
    TOO_LARGE,
    UploadObservation,
    UploadRefused,
    checked_chunks,
)
from app.platform.organizations.api import (
    Action,
    OrganizationContext,
    can,
    find_organization_context,
    lock_organization_for_count,
    lock_role_for_write,
)

logger = logging.getLogger(__name__)

SIGNED_URL_LIFETIME = dt.timedelta(minutes=10)
STAGING_PREFIX = "staging"


@dataclass(frozen=True)
class FileView:
    """A published file as the caller sees it."""

    id: uuid.UUID
    name: str
    size_bytes: int
    type: str
    created_at: dt.datetime


@dataclass(frozen=True)
class UploadInstructions:
    """Step 1's answer: the file, and where and how to send its bytes."""

    file_id: uuid.UUID
    upload_url: str
    method: str
    headers: Mapping[str, str]


@dataclass(frozen=True)
class NotFound:
    """No file of this organization the caller may use (or the caller is no longer a member)."""


@dataclass(frozen=True)
class Forbidden:
    """The caller's role does not allow this."""


@dataclass(frozen=True)
class UnknownPolicy:
    """The use named has no policy."""


@dataclass(frozen=True)
class TooLarge:
    """The announced or the real size is over the policy's limit."""


@dataclass(frozen=True)
class TypeNotAllowed:
    """The announced or the detected type is not one the policy allows."""


@dataclass(frozen=True)
class UploadClosed:
    """The file takes no content now: it was received, claimed, refused or is of the other mode."""


@dataclass(frozen=True)
class NotReceived:
    """Completion was asked and no content is there to complete."""


@dataclass(frozen=True)
class Download:
    """A ready file, and its bytes: the first chunk has already been read, so a missing object is known."""

    file: FileView
    chunks: AsyncIterator[bytes]


def staging_key_of(policy_name: str, storage_key: str) -> str:
    """The key a direct upload's signed URL points to; the final key never is one."""
    return f"{STAGING_PREFIX}/{policy_name}/{storage_key}"


def policy_of_staging_key(key: str) -> str | None:
    """The policy name inside a staging key, or `None` when the key is not one."""
    parts = key.split("/", 2)
    return parts[1] if len(parts) == 3 and parts[0] == STAGING_PREFIX else None  # noqa: PLR2004


def view_of(stored: File) -> FileView:
    """The view of a `ready` row, which always has its size and type."""
    assert stored.size_bytes is not None  # noqa: S101 - `ready_has_size_and_type` guarantees it
    assert stored.detected_type is not None  # noqa: S101
    return FileView(
        stored.id, stored.display_name, stored.size_bytes, stored.detected_type, stored.created_at
    )


async def _refused(
    session: AsyncSession, context: OrganizationContext, action: Action, *, write: bool
) -> NotFound | Forbidden | None:
    """`None` when the caller still holds a role that allows the action in this organization."""

    if write:
        role = await lock_role_for_write(session, context)
    else:
        current = await find_organization_context(
            session, context.organization_id, context.account_id
        )
        role = None if current is None else current.role
    if role is None:
        return NotFound()
    return None if can(role, action) else Forbidden()


async def start_upload(  # noqa: PLR0913 - what one request needs, each part given
    engine: AsyncEngine,
    storage: FileStorage,
    context: OrganizationContext,
    policies: Mapping[str, UploadPolicy],
    *,
    policy_name: str,
    display_name: str,
    announced_size: int,
    announced_type: str,
    limits: StorageLimits,
    now: dt.datetime,
    base_path: str,
) -> (
    UploadInstructions
    | NotFound
    | Forbidden
    | UnknownPolicy
    | TooLarge
    | TypeNotAllowed
    | StorageQuotaReached
    | TooManyPendingUploads
):
    """Step 1: every check that needs no byte, then the `pending` row and the address."""
    policy = policies.get(policy_name)
    if policy is None:
        return UnknownPolicy()
    if announced_size > policy.max_size:
        return TooLarge()
    if announced_type not in policy.types:
        return TypeNotAllowed()
    file_id = uuid.uuid7()
    async with unit_of_work(engine) as session:
        await lock_organization_for_count(session, context.organization_id)
        refusal = await _refused(session, context, Action.FILE_UPLOAD, write=True)
        if refusal is not None:
            return refusal
        use = await read_storage_use(session, organization_id=context.organization_id)
        over_limit = refusal_of_new_upload(use, limits, announced_size)
        if over_limit is not None:
            return over_limit
        stored = await create_pending(
            session,
            file_id=file_id,
            organization_id=context.organization_id,
            purpose=ATTACHMENT,
            account_id=None,
            display_name=display_name,
            upload_policy=policy_name,
            announced_size_bytes=announced_size,
        )
        storage_key = stored.storage_key
    if policy.transfer == "api":
        return UploadInstructions(
            file_id,
            f"{base_path}/api/orgs/{context.organization_id}/files/{file_id}/content",
            "PUT",
            {"Content-Type": "application/octet-stream"},
        )
    url = await storage.signed_url(
        staging_key_of(policy_name, storage_key), "PUT", SIGNED_URL_LIFETIME
    )
    return UploadInstructions(file_id, url, "PUT", {})


async def receive_content(  # noqa: PLR0913 - what one request needs, each part given
    engine: AsyncEngine,
    storage: FileStorage,
    context: OrganizationContext,
    policies: Mapping[str, UploadPolicy],
    *,
    file_id: uuid.UUID,
    chunks: AsyncIterator[bytes],
    limits: StorageLimits,
    now: dt.datetime,
) -> (
    FileView | NotFound | Forbidden | UploadClosed | TooLarge | TypeNotAllowed | StorageQuotaReached
):
    """API mode, step 2: the body streams to the final key and the row becomes `ready`."""
    async with unit_of_work(engine) as session:
        refusal = await _refused(session, context, Action.FILE_UPLOAD, write=True)
        if refusal is not None:
            return refusal
        stored = await read_file(session, file_id=file_id, organization_id=context.organization_id)
        if stored is None or stored.state not in (PENDING, READY):
            return NotFound()
        policy = policies.get(stored.upload_policy or "")
        if stored.state != PENDING or policy is None or policy.transfer != "api":
            return UploadClosed()
        claimed = await claim_upload(
            session, file_id=file_id, organization_id=context.organization_id, now=now
        )
        if isinstance(claimed, FileNotInState):
            return UploadClosed()
        storage_key = claimed.storage_key
    observation = UploadObservation()
    try:
        written = await storage.write(storage_key, checked_chunks(chunks, policy, observation))
    except UploadRefused as refused:
        await _abandon(engine, storage, context, file_id, [storage_key], now)
        return TooLarge() if refused.reason == TOO_LARGE else TypeNotAllowed()
    assert observation.detected_type is not None  # noqa: S101 - a stream with no type was refused
    published = await _publish(
        engine,
        context,
        file_id,
        size_bytes=written.size_bytes,
        detected_type=observation.detected_type,
        content_hash=written.content_hash,
        limits=limits,
        now=now,
    )
    return await _discard_unpublished(
        engine, storage, context, file_id, published, storage_key, now
    )


async def complete_upload(  # noqa: PLR0913 - what one request needs, each part given
    engine: AsyncEngine,
    storage: FileStorage,
    context: OrganizationContext,
    policies: Mapping[str, UploadPolicy],
    *,
    file_id: uuid.UUID,
    limits: StorageLimits,
    now: dt.datetime,
) -> (
    FileView
    | NotFound
    | Forbidden
    | UploadClosed
    | NotReceived
    | TooLarge
    | TypeNotAllowed
    | StorageQuotaReached
):
    """Step 3: say the upload is complete; in direct mode, check and publish what was uploaded."""
    async with unit_of_work(engine) as session:
        refusal = await _refused(session, context, Action.FILE_UPLOAD, write=False)
        if refusal is not None:
            return refusal
        stored = await read_file(session, file_id=file_id, organization_id=context.organization_id)
        if stored is None or stored.state not in (PENDING, READY):
            return NotFound()
        if stored.state == READY:
            return view_of(stored)
        policy = policies.get(stored.upload_policy or "")
        if policy is None or policy.transfer != "direct" or stored.upload_policy is None:
            # An API upload still waiting for its bytes, or a use that no longer exists.
            return NotReceived()
        final_key = stored.storage_key
        staging_key = staging_key_of(stored.upload_policy, final_key)
    return await _complete_direct(
        engine, storage, context, policy, file_id, staging_key, final_key, limits, now
    )


async def _complete_direct(  # noqa: PLR0913 - the parts of one completion
    engine: AsyncEngine,
    storage: FileStorage,
    context: OrganizationContext,
    policy: UploadPolicy,
    file_id: uuid.UUID,
    staging_key: str,
    final_key: str,
    limits: StorageLimits,
    now: dt.datetime,
) -> (
    FileView
    | NotFound
    | Forbidden
    | UploadClosed
    | NotReceived
    | TooLarge
    | TypeNotAllowed
    | StorageQuotaReached
):
    try:
        staged = await storage.stat(staging_key)
    except FileNotFoundInStorage:
        return NotReceived()
    async with unit_of_work(engine) as session:
        refusal = await _refused(session, context, Action.FILE_UPLOAD, write=True)
        if refusal is not None:
            return refusal
        claimed = await claim_upload(
            session, file_id=file_id, organization_id=context.organization_id, now=now
        )
        if isinstance(claimed, FileNotInState):
            return UploadClosed()
    # Checked once the upload is claimed, so only the request that owns it can abandon it.
    if staged.size_bytes > policy.max_size:
        await _abandon(engine, storage, context, file_id, [staging_key], now)
        return TooLarge()
    # The copy is the only thing ever served: no signed URL pointed to its key, so nothing can
    # write it again, and what is checked below is what stays.
    await storage.copy(staging_key, final_key)
    copied = await storage.stat(final_key)
    if copied.size_bytes > policy.max_size:
        await _abandon(engine, storage, context, file_id, [final_key, staging_key], now)
        return TooLarge()
    detected = detect_type(await _head(storage, final_key))
    if detected is None or detected not in policy.types:
        await _abandon(engine, storage, context, file_id, [final_key, staging_key], now)
        return TypeNotAllowed()
    await storage.delete(staging_key)
    # The hash stays empty: a task fills it in from the final object (ADR-0058).
    published = await _publish(
        engine,
        context,
        file_id,
        size_bytes=copied.size_bytes,
        detected_type=detected,
        content_hash=None,
        limits=limits,
        now=now,
    )
    return await _discard_unpublished(engine, storage, context, file_id, published, final_key, now)


async def _discard_unpublished[Outcome](  # noqa: PLR0913 - the parts of one refusal
    engine: AsyncEngine,
    storage: FileStorage,
    context: OrganizationContext,
    file_id: uuid.UUID,
    outcome: Outcome,
    key: str,
    now: dt.datetime,
) -> Outcome:
    """When the row could not be published, remove what this request wrote.

    A file over the organization's quota is abandoned like any refused upload. The
    only way `_publish` answers `UploadClosed` for a file this request claimed is that the cleanup
    of stale uploads (or an abandon) moved the row to `deleting` first: the cleanup won the race,
    and its task may already have run, so nobody else will remove this object.
    Deleting an absent object is not an error.
    """
    if isinstance(outcome, StorageQuotaReached):
        await _abandon(engine, storage, context, file_id, [key], now)
    if isinstance(outcome, UploadClosed):
        await storage.delete(key)
    return outcome


async def _head(storage: FileStorage, key: str) -> bytes:
    return b"".join([chunk async for chunk in storage.read_range(key, 0, HEAD_SIZE)])


async def _publish(  # noqa: PLR0913 - what storage reports of the object, each needed
    engine: AsyncEngine,
    context: OrganizationContext,
    file_id: uuid.UUID,
    *,
    size_bytes: int,
    detected_type: str,
    content_hash: str | None,
    limits: StorageLimits,
    now: dt.datetime,
) -> FileView | NotFound | Forbidden | UploadClosed | StorageQuotaReached:
    """`pending` to `ready`, if the real size still fits: the announced one is never trusted."""
    async with unit_of_work(engine) as session:
        await lock_organization_for_count(session, context.organization_id)
        refusal = await _refused(session, context, Action.FILE_UPLOAD, write=True)
        if refusal is not None:
            return refusal
        use_by_others = await read_storage_use(
            session, organization_id=context.organization_id, except_file_id=file_id
        )
        over_quota = refusal_of_publication(use_by_others, limits, size_bytes)
        if over_quota is not None:
            return over_quota
        moved = await mark_ready(
            session,
            file_id=file_id,
            organization_id=context.organization_id,
            size_bytes=size_bytes,
            detected_type=detected_type,
            content_hash=content_hash,
            now=now,
        )
        if isinstance(moved, FileNotInState):
            return UploadClosed()
        published = await read_file(
            session, file_id=file_id, organization_id=context.organization_id
        )
        assert published is not None  # noqa: S101 - it was just moved
        return view_of(published)


async def _abandon(  # noqa: PLR0913 - the parts of one refusal
    engine: AsyncEngine,
    storage: FileStorage,
    context: OrganizationContext,
    file_id: uuid.UUID,
    keys: list[str],
    now: dt.datetime,
) -> None:
    """A refused upload: the row is marked `deleting` and what was stored under the keys is removed.

    The objects are removed here at once as well as by the deletion task of ADR-0059
    (`consistency.remove_marked_files`), which finds the row `deleting`: both are safe to repeat,
    since deleting an absent object is not an error.
    """
    for key in keys:
        await storage.delete(key)
    async with unit_of_work(engine) as session:
        await abandon_upload(
            session, file_id=file_id, organization_id=context.organization_id, now=now
        )


async def read_view(
    engine: AsyncEngine, context: OrganizationContext, file_id: uuid.UUID
) -> FileView | NotFound | Forbidden:
    """The published file's description; a file that is not `ready` is not there."""
    async with unit_of_work(engine) as session:
        refusal = await _refused(session, context, Action.FILE_VIEW, write=False)
        if refusal is not None:
            return refusal
        stored = await read_file(session, file_id=file_id, organization_id=context.organization_id)
        if stored is None or stored.state != READY:
            return NotFound()
        return view_of(stored)


async def open_download(
    engine: AsyncEngine, storage: FileStorage, context: OrganizationContext, file_id: uuid.UUID
) -> Download | NotFound | Forbidden:
    """The permission is checked now; the bytes are read after the transaction is closed."""
    async with unit_of_work(engine) as session:
        refusal = await _refused(session, context, Action.FILE_VIEW, write=False)
        if refusal is not None:
            return refusal
        stored = await read_file(session, file_id=file_id, organization_id=context.organization_id)
        if stored is None or stored.state != READY:
            return NotFound()
        view, key = view_of(stored), stored.storage_key
    stream = storage.read(key)
    try:
        first = await anext(stream, b"")
    except FileNotFoundInStorage:
        logger.error("a ready file has no object", extra={"file_id": str(file_id)})  # noqa: TRY400
        return NotFound()
    return Download(view, _prefixed(first, stream))


async def open_account_download(  # noqa: PLR0913 - what one request needs, each part given
    engine: AsyncEngine,
    storage: FileStorage,
    *,
    account_id: uuid.UUID,
    purpose: str,
    valid_for: dt.timedelta,
    now: dt.datetime,
) -> Download | NotFound:
    """The account's own `ready` file of this purpose, unless it expired; read with no transaction open.

    The file is looked up by account, never through an organization, so only the account it
    belongs to can reach it, whoever owns the organization it is filed in (ADR-0055). Expiry is
    decided here, from the instant the file became ready, whatever the purge does (ADR-0079).
    """
    async with unit_of_work(engine) as session:
        stored = await read_latest_account_file(
            session, account_id=account_id, purpose=purpose, states=(READY,)
        )
        if stored is None or stored.updated_at + valid_for <= now:
            return NotFound()
        view, key = view_of(stored), stored.storage_key
    stream = storage.read(key)
    try:
        first = await anext(stream, b"")
    except FileNotFoundInStorage:
        logger.error("a ready file has no object", extra={"file_id": str(view.id)})  # noqa: TRY400
        return NotFound()
    return Download(view, _prefixed(first, stream))


async def _prefixed(first: bytes, rest: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    if first:
        yield first
    async for chunk in rest:
        yield chunk
