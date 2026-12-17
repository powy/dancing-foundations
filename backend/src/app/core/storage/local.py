"""`LocalFileStorage`: objects as files in a folder, for development and tests (ADR-0055, ADR-0057).

A write goes to a file of the folder's `.tmp` directory, is flushed to disk, then renamed over
the key: the rename is atomic, so a reader opens the old file or the new one, and one already
open keeps reading the old bytes. A failed write removes its temporary file. Keys never start a
segment with a dot (`validate_key`), so `.tmp` can never be a key and is never listed.

Every blocking call runs in a thread (ADR-0009). Signed URLs point to an application route that
checks the signature with `verify_signed_url`, so direct mode works on disk with no emulator
(ADR-0058); the route comes with the transfers.
"""

import asyncio
import contextlib
import datetime as dt
import hashlib
import hmac
import os
import stat as stat_module
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

from app.core.storage.interface import (
    FileNotFoundInStorage,
    InvalidStorageKey,
    StoredObject,
    validate_key,
    validate_prefix,
)

CHUNK_SIZE = 64 * 1024
TEMPORARY_FOLDER = ".tmp"
SIGNED_METHODS = ("GET", "PUT")


def sign(secret: bytes, key: str, method: str, expires_at: int) -> str:
    """The signature of a URL: what it allows (key, method) and until when, under the secret."""
    message = f"{method}\n{expires_at}\n{key}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def verify_signed_url(  # noqa: PLR0913 - what the URL carries, each part checked
    secret: bytes, key: str, method: str, expires_at: int, signature: str, now: dt.datetime
) -> bool:
    """True when the signature is the one `signed_url` made for this key and method, and is current."""
    if method not in SIGNED_METHODS or now.timestamp() >= expires_at:
        return False
    return hmac.compare_digest(sign(secret, key, method, expires_at).encode(), signature.encode())


class LocalFileStorage:
    """Stores each object as a file under `root`."""

    def __init__(
        self,
        root: Path,
        signing_secret: bytes,
        public_base_url: str,
        clock: Callable[[], dt.datetime],
    ) -> None:
        self._root = root
        self._secret = signing_secret
        self._base_url = public_base_url.rstrip("/")
        self._clock = clock

    def _path(self, key: str) -> Path:
        return self._root / validate_key(key)

    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        destination = self._path(key)
        temporary = await asyncio.to_thread(self._temporary_path)
        digest = hashlib.sha256()
        size = 0
        try:
            handle = await asyncio.to_thread(temporary.open, "wb")
            try:
                async for chunk in chunks:
                    digest.update(chunk)
                    size += len(chunk)
                    await asyncio.to_thread(handle.write, chunk)
                await asyncio.to_thread(_flush_to_disk, handle)
            finally:
                await asyncio.to_thread(handle.close)
            # The instant is the temporary file's, read before the rename: once the object is
            # published, another write to the key may replace it before this one answers.
            status = await asyncio.to_thread(temporary.stat)
            await asyncio.to_thread(_publish, temporary, destination)
        except BaseException:
            await asyncio.to_thread(temporary.unlink, missing_ok=True)
            raise
        modified_at = dt.datetime.fromtimestamp(status.st_mtime, dt.UTC)
        return StoredObject(key, size, modified_at, digest.hexdigest())

    def _temporary_path(self) -> Path:
        folder = self._root / TEMPORARY_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        return folder / uuid.uuid4().hex  # noqa: TID251

    async def read(self, key: str) -> AsyncIterator[bytes]:
        async for chunk in self._read(key, 0, None):
            yield chunk

    async def read_range(self, key: str, start: int, length: int) -> AsyncIterator[bytes]:
        if start < 0 or length < 0:
            raise ValueError("a range starts at 0 or more and has a length of 0 or more")
        async for chunk in self._read(key, start, length):
            yield chunk

    async def _read(self, key: str, start: int, length: int | None) -> AsyncIterator[bytes]:
        path = self._path(key)
        try:
            handle = await asyncio.to_thread(path.open, "rb")
        except FileNotFoundError, NotADirectoryError, IsADirectoryError:
            raise FileNotFoundInStorage(key) from None
        try:
            await asyncio.to_thread(handle.seek, start)
            remaining = length
            while remaining is None or remaining > 0:
                size = CHUNK_SIZE if remaining is None else min(CHUNK_SIZE, remaining)
                chunk = await asyncio.to_thread(handle.read, size)
                if not chunk:
                    return
                if remaining is not None:
                    remaining -= len(chunk)
                yield chunk
        finally:
            await asyncio.to_thread(handle.close)

    async def stat(self, key: str) -> StoredObject:
        path = self._path(key)
        try:
            status = await asyncio.to_thread(path.stat)
        except FileNotFoundError, NotADirectoryError:
            raise FileNotFoundInStorage(key) from None
        if stat_module.S_ISDIR(status.st_mode):
            raise FileNotFoundInStorage(key)
        return _object(key, status)

    async def list_prefix(self, prefix: str) -> AsyncIterator[StoredObject]:
        validate_prefix(prefix)
        found = await asyncio.to_thread(self._list, prefix)
        for stored in found:
            yield stored

    def _list(self, prefix: str) -> list[StoredObject]:
        folder = self._root / prefix.rstrip("/")
        if not folder.is_dir():
            return []
        found: list[StoredObject] = []
        for directory, names, files in os.walk(folder, onerror=_raise):
            names[:] = sorted(name for name in names if not name.startswith("."))
            for name in sorted(files):
                path = Path(directory) / name
                # A file deleted since the walk began is no longer there to list.
                with contextlib.suppress(FileNotFoundError):
                    status = path.stat()
                    found.append(_object(path.relative_to(self._root).as_posix(), status))
        return found

    async def copy(self, source_key: str, destination_key: str) -> None:
        if validate_key(source_key) == validate_key(destination_key):
            raise ValueError("an object is not copied onto itself")
        if not await self.exists(source_key):
            raise FileNotFoundInStorage(source_key)
        await self.write(destination_key, self.read(source_key))

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(_remove_object, self._path(key))

    async def exists(self, key: str) -> bool:
        try:
            await self.stat(key)
        except FileNotFoundInStorage:
            return False
        return True

    async def signed_url(self, key: str, method: str, expires_in: dt.timedelta) -> str:
        validate_key(key)
        if method not in SIGNED_METHODS:
            raise ValueError("a signed URL is for GET or PUT")
        if expires_in <= dt.timedelta(0):
            raise ValueError("a signed URL lives a positive time")
        expires_at = int((self._clock() + expires_in).timestamp())
        signature = sign(self._secret, key, method, expires_at)
        return (
            f"{self._base_url}/{quote(key)}?method={method}&expires={expires_at}"
            f"&signature={signature}"
        )


def _object(key: str, status: os.stat_result) -> StoredObject:
    modified_at = dt.datetime.fromtimestamp(status.st_mtime, dt.UTC)
    return StoredObject(key, status.st_size, modified_at)


def _flush_to_disk(handle: BinaryIO) -> None:
    handle.flush()
    os.fsync(handle.fileno())


def _publish(temporary: Path, destination: Path) -> None:
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temporary, destination)
    except NotADirectoryError, IsADirectoryError, FileExistsError:
        raise InvalidStorageKey("the key conflicts with another object's folder") from None


def _remove_object(path: Path) -> None:
    # A key that is only the folder of other objects names no object: nothing to remove.
    with contextlib.suppress(IsADirectoryError, NotADirectoryError):
        path.unlink(missing_ok=True)


def _raise(error: OSError) -> None:
    # `os.walk` skips a folder it cannot read unless told otherwise: a count must not be low in silence.
    raise error
