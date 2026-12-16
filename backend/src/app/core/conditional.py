"""The tag of a version and the `If-Match` that sends it back (ADR-0067).

A resource edited by people carries a version number. The server writes it as a quoted strong
tag, `"3"`, in the `ETag` header; the client sends the one it read in `If-Match`. A proxy that
compresses a response may make the tag weak (`W/"3"`): the same value with that prefix is
accepted. Only a pure function reads the header, so every route reads it the same way.
"""

from dataclasses import dataclass

WEAK_PREFIX = "W/"
MAX_VERSION_DIGITS = 10


@dataclass(frozen=True)
class NoIfMatch:
    """The request has no `If-Match`: a route that requires it answers `428`."""


@dataclass(frozen=True)
class IfMatchVersions:
    """The versions the `If-Match` names; a tag that is no version names none (and so `412`)."""

    versions: frozenset[int]


def etag_of(version: int) -> str:
    """The `ETag` of a version: a quoted strong tag."""
    return f'"{version}"'


def parse_if_match(header: str | None) -> NoIfMatch | IfMatchVersions:
    """The versions an `If-Match` value names; `*` and any tag that is no version name none."""
    if header is None or not header.strip():
        return NoIfMatch()
    versions = {_version_of(tag.strip()) for tag in header.split(",")}
    return IfMatchVersions(frozenset(version for version in versions if version is not None))


def _version_of(tag: str) -> int | None:
    unprefixed = tag.removeprefix(WEAK_PREFIX)
    if len(unprefixed) < 3 or unprefixed[0] != '"' or unprefixed[-1] != '"':
        return None
    digits = unprefixed[1:-1]
    # `isdecimal` also accepts digits of other scripts, which `int` would read as numbers.
    if not (digits.isascii() and digits.isdecimal()):
        return None
    # A version is a small integer: refuse a longer number before `int` reads it (it raises past
    # 4300 digits), so a huge tag is a mismatch, not an error.
    if len(digits) > MAX_VERSION_DIGITS:
        return None
    return int(digits)
