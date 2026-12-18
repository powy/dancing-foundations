"""The contract fails on an implementation that breaks a rule (ADR-0055).

Each class below is a `LocalFileStorage` with one rule broken. The check that guards the rule
must fail on it, and the others that do not depend on the rule must still pass: a suite that
accepts a faulty implementation proves nothing about the real ones.
"""

import asyncio
import datetime as dt
import hashlib
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from storage_contract import CHECKS

from app.core.storage import FileNotFoundInStorage, LocalFileStorage, StoredObject, validate_key

NOW = dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.UTC)


class Base(LocalFileStorage):
    def __init__(self, root: Path) -> None:
        super().__init__(root, b"secret", "http://localhost/storage", lambda: NOW)


class DeleteOfAbsentRaises(Base):
    async def delete(self, key: str) -> None:
        if not await self.exists(key):
            raise FileNotFoundInStorage(key)
        await super().delete(key)


class WriteInPlace(Base):
    """Writes straight to the key: a stream that fails leaves half a file, or damages the old one."""

    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as handle:
            async for chunk in chunks:
                handle.write(chunk)
        return await super().stat(key)


class WrongHash(Base):
    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
        stored = await super().write(key, chunks)
        return StoredObject(
            key, stored.size_bytes, stored.modified_at, hashlib.sha256(b"").hexdigest()
        )


class ReadOfMissingIsEmpty(Base):
    async def read(self, key: str) -> AsyncIterator[bytes]:
        if await self.exists(key):
            async for chunk in super().read(key):
                yield chunk


class RangeIgnoresStart(Base):
    async def read_range(self, key: str, start: int, length: int) -> AsyncIterator[bytes]:
        async for chunk in super().read_range(key, 0, length):
            yield chunk


class CopyMovesTheSource(Base):
    async def copy(self, source_key: str, destination_key: str) -> None:
        await super().copy(source_key, destination_key)
        await self.delete(source_key)


class CopyAliasesTheSource(Base):
    """A copy that is a link: writing the source afterward changes the copy too."""

    async def copy(self, source_key: str, destination_key: str) -> None:
        source = self._path(validate_key(source_key))
        if not source.exists():
            raise FileNotFoundInStorage(source_key)
        destination = self._path(destination_key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.unlink(missing_ok=True)
        destination.symlink_to(source)


class ListMatchesRawStrings(Base):
    """Lists `org/ab/…` under `org/a/`: a prefix compared as text, not as segments."""

    async def list_prefix(self, prefix: str) -> AsyncIterator[StoredObject]:
        async for stored in super().list_prefix(""):
            if stored.key.startswith(prefix.rstrip("/")):
                yield stored


class ListShowsTemporary(Base):
    """Lists the half-written files of a write in progress."""

    async def list_prefix(self, prefix: str) -> AsyncIterator[StoredObject]:
        for path in sorted(self._root.rglob("*")):
            if path.is_file():
                yield StoredObject(
                    path.relative_to(self._root).as_posix(),
                    path.stat().st_size,
                    NOW,
                )


class AcceptsAnyKey(Base):
    def _path(self, key: str) -> Path:
        return self._root / key.lstrip("/")


class SignedUrlIgnoresMethod(Base):
    async def signed_url(self, key: str, method: str, expires_in: dt.timedelta) -> str:
        return await super().signed_url(key, "GET", expires_in)


class StatReportsNoSize(Base):
    async def stat(self, key: str) -> StoredObject:
        stored = await super().stat(key)
        return StoredObject(key, 0, stored.modified_at)


FAULTS: list[tuple[type[Base], set[str]]] = [
    (DeleteOfAbsentRaises, {"deleting_an_absent_object_is_not_an_error"}),
    (
        WriteInPlace,
        {
            "a_failed_write_leaves_nothing_at_a_new_key",
            "a_failed_write_keeps_the_previous_bytes",
            "a_read_in_progress_returns_one_version_whole",
        },
    ),
    (WrongHash, {"write_returns_the_real_size_and_sha256"}),
    (ReadOfMissingIsEmpty, {"reading_a_missing_key_raises"}),
    (RangeIgnoresStart, {"read_range_gives_exactly_the_bytes_asked"}),
    (CopyMovesTheSource, {"copy_makes_a_second_object_and_keeps_the_first"}),
    (CopyAliasesTheSource, {"a_copy_is_a_snapshot_of_its_source"}),
    (ListMatchesRawStrings, {"list_prefix_matches_whole_segments_only"}),
    (ListShowsTemporary, {"a_write_in_progress_shows_nowhere"}),
    (AcceptsAnyKey, {"every_operation_refuses_an_invalid_key"}),
    (SignedUrlIgnoresMethod, {"signed_urls_are_per_key_and_method"}),
    (StatReportsNoSize, {"stat_gives_the_real_size_and_instant"}),
]


def failing_checks(implementation: type[Base], root: Path) -> set[str]:
    failed: set[str] = set()
    for number, (name, run) in enumerate(sorted(CHECKS.items())):
        folder = root / str(number)
        folder.mkdir()
        try:
            asyncio.run(run(implementation(folder)))
        except Exception, pytest.fail.Exception:  # noqa: BLE001
            failed.add(name)
    return failed


@pytest.mark.parametrize(("implementation", "guards"), FAULTS, ids=[f[0].__name__ for f in FAULTS])
def test_a_faulty_implementation_fails_the_check_of_its_rule(
    implementation: type[Base], guards: set[str], tmp_path: Path
) -> None:
    failed = failing_checks(implementation, tmp_path)
    assert guards <= failed


def test_the_unbroken_implementation_fails_nothing(tmp_path: Path) -> None:
    assert failing_checks(Base, tmp_path) == set()
