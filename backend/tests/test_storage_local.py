"""`LocalFileStorage` runs the contract of every implementation, then what is its own."""

import asyncio
import datetime as dt
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from storage_contract import CHECKS, KEY, Interrupted, failing_stream, read_all, stream

from app.core.storage import LocalFileStorage, verify_signed_url

SECRET = b"a-signing-secret-for-the-tests-only"
NOW = dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.UTC)


def make_storage(root: Path) -> LocalFileStorage:
    return LocalFileStorage(root, SECRET, "http://localhost:8000/storage/", lambda: NOW)


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_the_contract(name: str, tmp_path: Path) -> None:
    asyncio.run(CHECKS[name](make_storage(tmp_path)))


def test_the_contract_is_not_empty() -> None:
    assert len(CHECKS) >= 25


def test_a_failed_write_leaves_no_temporary_file(tmp_path: Path) -> None:
    storage = make_storage(tmp_path)

    async def failing() -> None:
        with pytest.raises(Interrupted):
            await storage.write(KEY, failing_stream(b"x"))

    asyncio.run(failing())
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


def test_a_key_that_is_the_folder_of_another_object_is_refused(tmp_path: Path) -> None:
    from app.core.storage import InvalidStorageKey  # noqa: PLC0415

    storage = make_storage(tmp_path)

    async def scenario() -> None:
        await storage.write("org/a/1", stream(b"x"))
        with pytest.raises(InvalidStorageKey):
            await storage.write("org/a", stream(b"y"))
        assert await read_all(storage, "org/a/1") == b"x"

    asyncio.run(scenario())
    assert [path for path in (tmp_path / ".tmp").iterdir()] == []


def test_a_signed_url_is_verified_by_the_route_that_serves_it(tmp_path: Path) -> None:
    storage = make_storage(tmp_path)
    url = asyncio.run(storage.signed_url(KEY, "PUT", dt.timedelta(minutes=5)))
    parsed = urlparse(url)
    query = {name: values[0] for name, values in parse_qs(parsed.query).items()}
    assert parsed.path == f"/storage/{KEY}"
    expires, signature = int(query["expires"]), query["signature"]
    assert query["method"] == "PUT"
    assert verify_signed_url(SECRET, KEY, "PUT", expires, signature, NOW)
    # Another key, another method, another secret, a changed expiry or a later instant fail.
    assert not verify_signed_url(SECRET, "org/other/x", "PUT", expires, signature, NOW)
    assert not verify_signed_url(SECRET, KEY, "GET", expires, signature, NOW)
    assert not verify_signed_url(b"another-secret", KEY, "PUT", expires, signature, NOW)
    assert not verify_signed_url(SECRET, KEY, "PUT", expires + 60, signature, NOW)
    assert not verify_signed_url(
        SECRET, KEY, "PUT", expires, signature, NOW + dt.timedelta(minutes=5)
    )
