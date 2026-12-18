"""The `FileStorage` interface and the rules every implementation follows (ADR-0055, ADR-0056).

Business code talks to this protocol, never to the disk or to an object store. The rules below
are checked by one contract suite that each implementation runs (`backend/tests/storage_contract.py`).

- A key is made of segments joined by `/`, written by the server (ADR-0055), never from a file
  name. `validate_key` is the one definition of a valid key: every operation refuses another with
  `InvalidStorageKey`, so an implementation never has to guess what a hostile key means.
- `write` is atomic: a reader sees the whole old object or the whole new one, never a mix, and a
  stream that fails leaves nothing at the key, or the previous object untouched. It returns the
  real size and the SHA-256 of what was stored.
- `read` and `read_range` of a missing key raise `FileNotFoundInStorage`, at the first iteration.
  A read in progress returns one version of the object, whole, even if the key is written again.
- `copy` makes an independent object: writing the source afterward does not change the copy. The
  source stays. Copying a key onto itself is a bug and raises `ValueError`.
- `delete` of an absent object is not an error (ADR-0059). `copy` of a missing source raises `FileNotFoundInStorage` and writes nothing.
- `list_prefix` takes an empty prefix or one that ends with `/`, and yields every object under it,
  whole segments only: `org/a/` never matches `org/ab/x`. Half-written data never shows.
- `signed_url` is for `GET` or `PUT` and a positive lifetime; anything else is a `ValueError`.

Whether a stored object may be written again is not decided here: the `files` table and its
service decide that a `ready` file's key is never written twice (ADR-0058, ADR-0059).
"""

import datetime as dt
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

MAX_KEY_LENGTH = 1024
MAX_SEGMENT_LENGTH = 255


class FileNotFoundInStorage(Exception):  # noqa: N818
    """The key names no object."""


class InvalidStorageKey(ValueError):  # noqa: N818
    """The key (or prefix) is not one this application writes."""


@dataclass(frozen=True)
class StoredObject:
    """What storage knows of an object: its real size and instant, not what a row claims.

    `content_hash` is the SHA-256 in hexadecimal when the operation computed it (`write`), and
    `None` when it would have meant reading the whole object (`stat`, `list_prefix`).
    """

    key: str
    size_bytes: int
    modified_at: dt.datetime
    content_hash: str | None = None


def validate_key(key: str) -> str:
    """Return the key, or raise `InvalidStorageKey`.

    Segments are non-empty, never start with a dot (so no `.` or `..`, and a folder of an
    implementation's own can never be a key), and hold no backslash, control character or NUL.
    """
    _check_segments(key, key.split("/"))
    return key


def validate_prefix(prefix: str) -> str:
    """Return the prefix, or raise `InvalidStorageKey`: empty, or valid segments ending with `/`."""
    if prefix == "":
        return prefix
    if not prefix.endswith("/"):
        raise InvalidStorageKey("a prefix is empty or ends with a slash")
    _check_segments(prefix, prefix[:-1].split("/"))
    return prefix


def _check_segments(whole: str, segments: list[str]) -> None:
    if not whole or len(whole.encode()) > MAX_KEY_LENGTH:
        raise InvalidStorageKey("a key is 1 to 1024 bytes long")
    for segment in segments:
        if len(segment.encode()) > MAX_SEGMENT_LENGTH:
            raise InvalidStorageKey("a segment is at most 255 bytes long")
        if segment == "" or segment.startswith("."):
            raise InvalidStorageKey("a segment is not empty and does not start with a dot")
        if any(ord(character) < 32 or character in "\\\x7f" for character in segment):
            raise InvalidStorageKey("a segment holds no backslash or control character")


class FileStorage(Protocol):
    """The operations of ADR-0055; each is there because a decision needs it."""

    async def write(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject: ...

    # An async generator is declared without `async`: with it, the signature would describe a
    # coroutine that returns an iterator.
    def read(self, key: str) -> AsyncIterator[bytes]: ...

    def read_range(self, key: str, start: int, length: int) -> AsyncIterator[bytes]: ...

    async def stat(self, key: str) -> StoredObject: ...

    def list_prefix(self, prefix: str) -> AsyncIterator[StoredObject]: ...

    async def copy(self, source_key: str, destination_key: str) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def exists(self, key: str) -> bool: ...

    async def signed_url(self, key: str, method: str, expires_in: dt.timedelta) -> str: ...
