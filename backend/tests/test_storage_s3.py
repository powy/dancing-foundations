"""`S3FileStorage` runs the contract of every implementation, against a real S3 server (ADR-0057).

The server is the SeaweedFS emulator of `mise run services:storage`, with the bucket and the keys
of `infra/docker-compose.yml` and `infra/seaweedfs/s3.json`. The tests carry `storage_s3` and run
with `mise run test:storage`, not with the everyday `mise run test`. One bucket serves them all, so
they run one after another and each starts from an empty bucket.
"""

import asyncio
import datetime as dt
import os
from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from pydantic import SecretStr
from storage_contract import CHECKS, KEY, Interrupted, failing_stream, read_all, stream

from app.core.config import Environment, Settings
from app.core.storage import (
    FileNotFoundInStorage,
    FileStorage,
    S3FileStorage,
    StoredObject,
    make_s3_store,
)
from app.platform.files.api import create_storage

pytestmark = pytest.mark.storage_s3

ACCESS_KEY = "storage-test-access-key"
SECRET_KEY = "storage-test-secret-key-for-the-emulator-only"  # noqa: S105 - the emulator's own


def read_setting(name: str, default: str) -> str:
    """A setting of the emulator, as `mise` loads it from `.env`; the defaults are those of `.env.example`."""
    return os.environ.get(name, default)  # noqa: TID251 - the test server's own address


def endpoint() -> str:
    return f"http://127.0.0.1:{read_setting('STORAGE_PORT', '8333')}"


def bucket() -> str:
    return read_setting("STORAGE_BUCKET", "storage-test")


def make_storage() -> S3FileStorage:
    return S3FileStorage(
        make_s3_store(
            bucket=bucket(),
            endpoint=endpoint(),
            region="us-east-1",
            access_key_id=ACCESS_KEY,
            secret_access_key=SECRET_KEY,
        )
    )


async def empty(storage: FileStorage) -> None:
    keys = [stored.key async for stored in storage.list_prefix("")]
    await asyncio.gather(*(storage.delete(key) for key in keys))


@pytest.fixture
def storage() -> Iterator[S3FileStorage]:
    """A storage on an empty bucket, emptied again afterward."""
    found = make_storage()
    asyncio.run(empty(found))
    yield found
    asyncio.run(empty(found))


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_the_contract(name: str, storage: S3FileStorage) -> None:
    asyncio.run(CHECKS[name](storage))


def test_the_contract_is_not_empty() -> None:
    assert len(CHECKS) >= 25


def test_a_failed_multipart_write_leaves_nothing(storage: S3FileStorage) -> None:
    async def scenario() -> None:
        # More than one part, so the library has started a multipart upload when the stream fails.
        big = b"x" * (6 * 1024 * 1024)
        with pytest.raises(Interrupted):
            await storage.write(KEY, failing_stream(big, big))
        assert not await storage.exists(KEY)
        assert [stored.key async for stored in storage.list_prefix("")] == []

    asyncio.run(scenario())


def test_a_large_object_is_written_and_read_whole(storage: S3FileStorage) -> None:
    async def scenario() -> None:
        part = bytes(range(256)) * 4096
        content = part * 13  # 13 MiB: several parts
        stored = await storage.write(KEY, stream(*(part for _ in range(13))))
        assert stored.size_bytes == len(content)
        assert await read_all(storage, KEY) == content

    asyncio.run(scenario())


def test_a_signed_url_gives_the_object_to_a_plain_http_client(storage: S3FileStorage) -> None:
    async def scenario() -> None:
        await storage.write(KEY, stream(b"served by signature"))
        get_url = await storage.signed_url(KEY, "GET", dt.timedelta(minutes=5))
        put_url = await storage.signed_url("org/11111111/cccccccc", "PUT", dt.timedelta(minutes=5))
        async with httpx.AsyncClient() as client:
            assert (await client.get(get_url)).content == b"served by signature"
            assert (await client.put(put_url, content=b"sent by signature")).is_success
            # The signature is for one key: another is refused.
            other = get_url.replace(KEY, "org/11111111/dddddddd")
            assert (await client.get(other)).status_code == 403
        assert await read_all(storage, "org/11111111/cccccccc") == b"sent by signature"

    asyncio.run(scenario())


class DeleteOfAbsentRaises(S3FileStorage):
    async def delete(self, key: str) -> None:
        if not await self.exists(key):
            raise FileNotFoundInStorage(key)
        await super().delete(key)


class ListByRawPrefix(S3FileStorage):
    """Lists by the text of the prefix, as the raw S3 protocol does: `org/a/` is fine, but so is `org/a`."""

    async def list_prefix(self, prefix: str) -> AsyncIterator[StoredObject]:
        async for stored in super().list_prefix(""):
            if stored.key.startswith(prefix.removesuffix("/")):
                yield stored


@pytest.mark.parametrize(
    ("faulty", "failing_check"),
    [
        (DeleteOfAbsentRaises, "deleting_an_absent_object_is_not_an_error"),
        (ListByRawPrefix, "list_prefix_matches_whole_segments_only"),
    ],
)
def test_the_contract_fails_on_a_faulty_s3_implementation(
    faulty: type[S3FileStorage], failing_check: str, storage: S3FileStorage
) -> None:
    broken = faulty(make_storage()._store)  # noqa: SLF001 - the same store, another behavior
    with pytest.raises((AssertionError, FileNotFoundInStorage)):
        asyncio.run(CHECKS[failing_check](broken))


def test_a_signed_url_over_seven_days_is_refused(storage: S3FileStorage) -> None:
    with pytest.raises(ValueError, match="7 days"):
        asyncio.run(storage.signed_url(KEY, "GET", dt.timedelta(days=8)))


def test_the_settings_choose_a_storage_that_stores_and_serves_through_the_emulator() -> None:
    settings = Settings(
        environment=Environment.TEST,
        storage_directory=None,  # `mise` sets the folder of development for every command
        storage_s3_bucket=bucket(),
        storage_s3_endpoint=endpoint(),
        storage_s3_access_key_id=ACCESS_KEY,
        storage_s3_secret_access_key=SecretStr(SECRET_KEY),
    )
    chosen = create_storage(settings)
    assert isinstance(chosen, S3FileStorage)

    async def scenario() -> None:
        await empty(chosen)
        await chosen.write(KEY, stream(b"chosen by settings"))
        assert await read_all(chosen, KEY) == b"chosen by settings"
        url = await chosen.signed_url(KEY, "GET", dt.timedelta(minutes=5))
        async with httpx.AsyncClient() as client:
            assert (await client.get(url)).content == b"chosen by settings"
        await empty(chosen)

    asyncio.run(scenario())
