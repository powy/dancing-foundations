"""`S3FileStorage`: objects in a bucket of any store that speaks the S3 protocol (ADR-0056, ADR-0057).

The library is obstore, whose calls are native async: nothing here runs in a thread. Only the
common core of the protocol is used (put, get, ranged get, head, list, copy, delete, signed URLs),
no AWS-specific feature, so a project changes the provider with settings alone (endpoint, region,
bucket, keys).

An object store has no rename and no directory: a `put` is atomic (a reader sees the whole old
object or the whole new one, and a stream that fails never publishes anything at the key),
checks them against a real server rather than trusting this paragraph.
"""

import datetime as dt
import hashlib
from collections.abc import AsyncGenerator, AsyncIterator
from typing import TYPE_CHECKING, Literal

import obstore
from obstore.store import S3Store

from app.core.storage.interface import (
    FileNotFoundInStorage,
    StoredObject,
    validate_key,
    validate_prefix,
)

if TYPE_CHECKING:
    from obstore import ObjectMeta

SIGNED_METHODS = ("GET", "PUT")
CONNECT_TIMEOUT = dt.timedelta(seconds=5)
# A request is cut after this long in all, its body included: a read is one request, so an object
# a client takes longer than this to receive is cut mid-stream. Writes are many requests (parts).
REQUEST_TIMEOUT = dt.timedelta(minutes=15)
# SigV4 refuses a signed URL that lives longer.
MAX_SIGNED_URL_LIFETIME = dt.timedelta(days=7)
MAX_RETRIES = 3
RETRY_TIMEOUT = dt.timedelta(seconds=30)


def make_s3_store(  # noqa: PLR0913 - the settings of a bucket, each one named
    *,
    bucket: str,
    endpoint: str | None,
    region: str,
    access_key_id: str,
    secret_access_key: str,
) -> S3Store:
    """A store for one bucket, with explicit timeouts and bounded retries (ADR-0065).

    `endpoint` is `None` for Amazon's own, an address for another provider or an emulator; plain
    HTTP is allowed only for an `http://` endpoint. Requests use the path style
    (`endpoint/bucket/key`), which every provider and emulator accepts.
    """
    return S3Store(
        bucket,
        endpoint=endpoint,
        region=region,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        virtual_hosted_style_request=False,
        client_options={
            "allow_http": endpoint is not None and endpoint.startswith("http://"),
            "connect_timeout": CONNECT_TIMEOUT,
            "timeout": REQUEST_TIMEOUT,
        },
        retry_config={"max_retries": MAX_RETRIES, "retry_timeout": RETRY_TIMEOUT},
    )


class S3FileStorage:
    """Stores each object under its key in the bucket of `store`."""

    def __init__(self, store: S3Store) -> None:
        self._store = store

    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        validate_key(key)
        digest = hashlib.sha256()
        size = 0

        async def counted() -> AsyncGenerator[bytes]:
            nonlocal size
            async for chunk in chunks:
                if chunk:
                    digest.update(chunk)
                    size += len(chunk)
                    yield chunk

        # An empty stream gives the library nothing to send: an empty object is put whole.
        source = counted()
        try:
            head = await anext(source, None)
            if head is None:
                await obstore.put_async(self._store, key, b"")
            else:
                await obstore.put_async(self._store, key, _prepend(head, source))
        finally:
            await source.aclose()
        stored = await self.stat(key)
        return StoredObject(key, size, stored.modified_at, digest.hexdigest())

    async def read(self, key: str) -> AsyncIterator[bytes]:
        validate_key(key)
        async for chunk in self._get(key, None):
            yield chunk

    async def read_range(self, key: str, start: int, length: int) -> AsyncIterator[bytes]:
        validate_key(key)
        if start < 0 or length < 0:
            raise ValueError("a range starts at 0 or more and has a length of 0 or more")
        # The server refuses a range that is empty or starts after the end; the contract gives
        # the bytes that exist, so the range is cut to the object first (and a missing key raises).
        size = (await self.stat(key)).size_bytes
        end = min(start + length, size)
        if start >= end:
            return
        async for chunk in self._get(key, (start, end)):
            yield chunk

    async def _get(self, key: str, byte_range: tuple[int, int] | None) -> AsyncIterator[bytes]:
        try:
            result = await obstore.get_async(
                self._store, key, options={"range": byte_range} if byte_range else None
            )
        except FileNotFoundError:
            raise FileNotFoundInStorage(key) from None
        async for chunk in result:
            yield bytes(chunk)

    async def stat(self, key: str) -> StoredObject:
        validate_key(key)
        try:
            meta = await obstore.head_async(self._store, key)
        except FileNotFoundError:
            raise FileNotFoundInStorage(key) from None
        return _object(meta)

    async def list_prefix(self, prefix: str) -> AsyncIterator[StoredObject]:
        validate_prefix(prefix)
        # obstore's prefix is made of whole segments, with or without the trailing slash.
        stream = obstore.list(self._store, prefix.rstrip("/") or None)
        async for batch in stream:
            for meta in batch:
                yield _object(meta)

    async def copy(self, source_key: str, destination_key: str) -> None:
        if validate_key(source_key) == validate_key(destination_key):
            raise ValueError("an object is not copied onto itself")
        try:
            await obstore.copy_async(self._store, source_key, destination_key)
        except FileNotFoundError:
            raise FileNotFoundInStorage(source_key) from None

    async def delete(self, key: str) -> None:
        validate_key(key)
        try:
            await obstore.delete_async(self._store, key)
        except FileNotFoundError:
            return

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
        if expires_in > MAX_SIGNED_URL_LIFETIME:
            raise ValueError("a signed URL lives at most 7 days")
        return await obstore.sign_async(self._store, _http_method(method), key, expires_in)


async def _prepend(first: bytes, rest: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    yield first
    async for chunk in rest:
        yield chunk


def _http_method(method: str) -> Literal["GET", "PUT"]:
    return "GET" if method == "GET" else "PUT"


def _object(meta: ObjectMeta) -> StoredObject:
    return StoredObject(meta["path"], meta["size"], meta["last_modified"])
