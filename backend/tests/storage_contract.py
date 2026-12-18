"""The contract every `FileStorage` implementation runs (ADR-0055, ADR-0056).

Each check takes an empty storage and raises `AssertionError` when a rule of
`app.core.storage.interface` is broken. An implementation's test module runs `CHECKS` against its
own storage (`test_storage_local.py`); `test_storage_contract_faults.py` runs them against
implementations that break one rule each and expects the matching check to fail, so the suite is
known to catch what it says it catches.
"""

import asyncio
import datetime as dt
import hashlib
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest

from app.core.clock import utc_now
from app.core.storage import (
    FileNotFoundInStorage,
    FileStorage,
    InvalidStorageKey,
    StoredObject,
)

Check = Callable[[FileStorage], Awaitable[None]]
CHECKS: dict[str, Check] = {}

KEY = "org/11111111/aaaaaaaa"
OTHER = "org/11111111/bbbbbbbb"


def check(function: Check) -> Check:
    CHECKS[function.__name__.removeprefix("check_")] = function
    return function


class Interrupted(Exception):  # noqa: N818
    """What a stream that fails half way raises."""


async def stream(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part
        await asyncio.sleep(0)


async def failing_stream(*parts: bytes) -> AsyncIterator[bytes]:
    async for part in stream(*parts):
        yield part
    raise Interrupted


async def read_all(storage: FileStorage, key: str) -> bytes:
    return b"".join([chunk async for chunk in storage.read(key)])


async def listed(storage: FileStorage, prefix: str) -> list[str]:
    return sorted([stored.key async for stored in storage.list_prefix(prefix)])


@check
async def check_write_returns_the_real_size_and_sha256(storage: FileStorage) -> None:
    stored = await storage.write(KEY, stream(b"hello ", b"world"))
    assert stored.key == KEY
    assert stored.size_bytes == len(b"hello world")
    assert stored.content_hash == hashlib.sha256(b"hello world").hexdigest()
    assert stored.modified_at.tzinfo is not None


@check
async def check_write_then_read_gives_the_same_bytes(storage: FileStorage) -> None:
    content = bytes(range(256)) * 3000 + b"tail"
    await storage.write(KEY, stream(content[:1], content[1:70_001], content[70_001:]))
    assert await read_all(storage, KEY) == content


@check
async def check_an_empty_object_is_an_object(storage: FileStorage) -> None:
    stored = await storage.write(KEY, stream())
    assert stored.size_bytes == 0
    assert stored.content_hash == hashlib.sha256(b"").hexdigest()
    assert await storage.exists(KEY)
    assert await read_all(storage, KEY) == b""


@check
async def check_writing_an_existing_key_replaces_the_whole_object(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"first version, the longer one"))
    await storage.write(KEY, stream(b"second"))
    assert await read_all(storage, KEY) == b"second"
    assert (await storage.stat(KEY)).size_bytes == len(b"second")


@check
async def check_a_failed_write_leaves_nothing_at_a_new_key(storage: FileStorage) -> None:
    with pytest.raises(Interrupted):
        await storage.write(KEY, failing_stream(b"half of ", b"a file"))
    assert not await storage.exists(KEY)
    assert await listed(storage, "") == []


@check
async def check_a_failed_write_keeps_the_previous_bytes(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"published"))
    with pytest.raises(Interrupted):
        await storage.write(KEY, failing_stream(b"never ", b"complete"))
    assert await read_all(storage, KEY) == b"published"
    assert await listed(storage, "") == [KEY]


@check
async def check_a_read_in_progress_returns_one_version_whole(storage: FileStorage) -> None:
    old = b"o" * 300_000
    await storage.write(KEY, stream(old))
    reader = storage.read(KEY)
    first = await anext(reader)
    await storage.write(KEY, stream(b"n" * 300_000))
    rest = b"".join([chunk async for chunk in reader])
    assert first + rest in (old, b"n" * 300_000)
    assert await read_all(storage, KEY) == b"n" * 300_000


@check
async def check_reading_a_missing_key_raises(storage: FileStorage) -> None:
    with pytest.raises(FileNotFoundInStorage):
        await anext(storage.read(KEY))
    with pytest.raises(FileNotFoundInStorage):
        await anext(storage.read_range(KEY, 0, 1))


@check
async def check_stat_of_a_missing_key_raises(storage: FileStorage) -> None:
    with pytest.raises(FileNotFoundInStorage):
        await storage.stat(KEY)


@check
async def check_stat_gives_the_real_size_and_instant(storage: FileStorage) -> None:
    before = utc_now() - dt.timedelta(minutes=5)
    await storage.write(KEY, stream(b"12345"))
    stored = await storage.stat(KEY)
    assert stored.key == KEY
    assert stored.size_bytes == 5
    assert before < stored.modified_at < utc_now() + dt.timedelta(minutes=5)


@check
async def check_exists_follows_writes_and_deletes(storage: FileStorage) -> None:
    assert not await storage.exists(KEY)
    await storage.write(KEY, stream(b"x"))
    assert await storage.exists(KEY)
    await storage.delete(KEY)
    assert not await storage.exists(KEY)


@check
async def check_read_range_gives_exactly_the_bytes_asked(storage: FileStorage) -> None:
    content = bytes(range(256)) * 600
    await storage.write(KEY, stream(content))
    for start, length in [(0, 4), (10, 100), (65_530, 20), (len(content) - 3, 3)]:
        chunks = [chunk async for chunk in storage.read_range(KEY, start, length)]
        assert b"".join(chunks) == content[start : start + length], (start, length)


@check
async def check_read_range_stops_at_the_end_of_the_object(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"0123456789"))
    assert b"".join([c async for c in storage.read_range(KEY, 7, 100)]) == b"789"
    assert b"".join([c async for c in storage.read_range(KEY, 50, 10)]) == b""
    assert b"".join([c async for c in storage.read_range(KEY, 2, 0)]) == b""


@check
async def check_read_range_refuses_a_negative_range(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"0123456789"))
    with pytest.raises(ValueError, match="range"):
        await anext(storage.read_range(KEY, -1, 3))
    with pytest.raises(ValueError, match="range"):
        await anext(storage.read_range(KEY, 0, -3))


@check
async def check_deleting_an_absent_object_is_not_an_error(storage: FileStorage) -> None:
    await storage.delete(KEY)
    await storage.write(KEY, stream(b"x"))
    await storage.delete(KEY)
    await storage.delete(KEY)


@check
async def check_delete_removes_only_that_object(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"a"))
    await storage.write(OTHER, stream(b"b"))
    await storage.delete(KEY)
    assert await read_all(storage, OTHER) == b"b"


@check
async def check_copy_makes_a_second_object_and_keeps_the_first(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"content"))
    await storage.copy(KEY, OTHER)
    assert await read_all(storage, KEY) == b"content"
    assert await read_all(storage, OTHER) == b"content"


@check
async def check_a_copy_is_a_snapshot_of_its_source(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"as copied"))
    await storage.copy(KEY, OTHER)
    await storage.write(KEY, stream(b"changed afterward"))
    assert await read_all(storage, OTHER) == b"as copied"
    await storage.delete(KEY)
    assert await read_all(storage, OTHER) == b"as copied"


@check
async def check_copy_replaces_an_existing_destination(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"new"))
    await storage.write(OTHER, stream(b"old and longer"))
    await storage.copy(KEY, OTHER)
    assert await read_all(storage, OTHER) == b"new"


@check
async def check_copy_of_a_missing_source_raises_and_writes_nothing(storage: FileStorage) -> None:
    with pytest.raises(FileNotFoundInStorage):
        await storage.copy(KEY, OTHER)
    assert not await storage.exists(OTHER)


@check
async def check_copy_onto_itself_is_refused_and_changes_nothing(storage: FileStorage) -> None:
    await storage.write(KEY, stream(b"content"))
    with pytest.raises(ValueError, match="itself"):
        await storage.copy(KEY, KEY)
    assert await read_all(storage, KEY) == b"content"


@check
async def check_list_prefix_yields_the_objects_under_it_with_their_size(
    storage: FileStorage,
) -> None:
    await storage.write("org/a/1", stream(b"one"))
    await storage.write("org/a/deep/2", stream(b"two!"))
    await storage.write("org/ab/3", stream(b"three"))
    await storage.write("account/z/4", stream(b""))
    found: dict[str, StoredObject] = {s.key: s async for s in storage.list_prefix("org/a/")}
    assert sorted(found) == ["org/a/1", "org/a/deep/2"]
    assert found["org/a/1"].size_bytes == 3
    assert found["org/a/deep/2"].size_bytes == 4
    assert found["org/a/1"].modified_at.tzinfo is not None
    assert await listed(storage, "") == ["account/z/4", "org/a/1", "org/a/deep/2", "org/ab/3"]


@check
async def check_list_prefix_matches_whole_segments_only(storage: FileStorage) -> None:
    await storage.write("org/ab/3", stream(b"x"))
    assert await listed(storage, "org/a/") == []
    assert await listed(storage, "nothing/") == []


@check
async def check_a_write_in_progress_shows_nowhere(storage: FileStorage) -> None:
    paused = asyncio.Event()
    resume = asyncio.Event()

    async def slow() -> AsyncIterator[bytes]:
        yield b"first half"
        paused.set()
        await resume.wait()
        yield b" second half"

    writing = asyncio.create_task(storage.write(KEY, slow()))
    await paused.wait()
    try:
        assert not await storage.exists(KEY)
        assert await listed(storage, "") == []
    finally:
        resume.set()
        await writing
    assert await listed(storage, "") == [KEY]


@check
async def check_list_prefix_is_empty_for_an_empty_storage(storage: FileStorage) -> None:
    assert await listed(storage, "") == []


@check
async def check_every_operation_refuses_an_invalid_key(storage: FileStorage) -> None:
    for bad in [
        "",
        "/abs",
        "a//b",
        "a/",
        "../x",
        "a/../b",
        "a/./b",
        ".tmp/x",
        "a\\b",
        "a\x00b",
        "a\x7fb",
        "a/.x",
        "a/" + "x" * 300,
        "k" * 1100,
    ]:
        with pytest.raises(InvalidStorageKey):
            await storage.write(bad, stream(b"x"))
        with pytest.raises(InvalidStorageKey):
            await anext(storage.read(bad))
        with pytest.raises(InvalidStorageKey):
            await anext(storage.read_range(bad, 0, 1))
        with pytest.raises(InvalidStorageKey):
            await storage.stat(bad)
        with pytest.raises(InvalidStorageKey):
            await storage.exists(bad)
        with pytest.raises(InvalidStorageKey):
            await storage.delete(bad)
        with pytest.raises(InvalidStorageKey):
            await storage.copy(bad, OTHER)
        with pytest.raises(InvalidStorageKey):
            await storage.copy(OTHER, bad)
        with pytest.raises(InvalidStorageKey):
            await storage.signed_url(bad, "GET", dt.timedelta(minutes=1))
    for bad_prefix in ["org", "/org/", "org//", "../"]:
        with pytest.raises(InvalidStorageKey):
            await anext(storage.list_prefix(bad_prefix))
    assert await listed(storage, "") == []


@check
async def check_signed_urls_are_per_key_and_method(storage: FileStorage) -> None:
    lifetime = dt.timedelta(minutes=5)
    get_url = await storage.signed_url(KEY, "GET", lifetime)
    put_url = await storage.signed_url(KEY, "PUT", lifetime)
    other_url = await storage.signed_url(OTHER, "GET", lifetime)
    assert get_url and get_url != put_url
    assert get_url != other_url


@check
async def check_a_signed_url_refuses_another_method_or_a_lifetime_of_zero(
    storage: FileStorage,
) -> None:
    with pytest.raises(ValueError, match="GET or PUT"):
        await storage.signed_url(KEY, "DELETE", dt.timedelta(minutes=1))
    with pytest.raises(ValueError, match="positive"):
        await storage.signed_url(KEY, "GET", dt.timedelta(0))
    with pytest.raises(ValueError, match="positive"):
        await storage.signed_url(KEY, "GET", dt.timedelta(seconds=-5))
