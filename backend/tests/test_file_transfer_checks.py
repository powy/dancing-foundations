"""What an upload's bytes are checked against, with no database or storage (ADR-0055, ADR-0058).

The type is read from the first bytes and never from what the client says, and the size is
counted as the bytes arrive, so an oversized stream stops being read at the limit.
"""

import asyncio
from collections.abc import AsyncIterator

import pytest

from app.platform.files.content_type import detect_type
from app.platform.files.policies import DOCUMENTS, GIF, JPEG, PDF, PNG, TEXT, WEBP, UploadPolicy
from app.platform.files.routes import content_disposition
from app.platform.files.transfers import policy_of_staging_key, staging_key_of
from app.platform.files.upload_stream import (
    TOO_LARGE,
    TYPE_NOT_ALLOWED,
    UploadObservation,
    UploadRefused,
    checked_chunks,
)

PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
POLICY = UploadPolicy(max_size=1000, types=DOCUMENTS, transfer="api")


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (b"%PDF-1.7\n", PDF),
        (PNG_HEAD, PNG),
        (b"\xff\xd8\xff\xe0\x00\x10JFIF", JPEG),
        (b"GIF89a\x01\x00", GIF),
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", WEBP),
        (b"plain words\nand a line", TEXT),
        ("café".encode()[:-1], TEXT),
        (b"<html><script>alert(1)</script></html>\x00", None),
        (b"MZ\x90\x00\x03\x00\x00\x00", None),
        (b"", None),
        (b"text with a NUL \x00 inside", None),
    ],
)
def test_the_type_comes_from_the_first_bytes(head: bytes, expected: str | None) -> None:
    assert detect_type(head) == expected


async def _stream(chunks: list[bytes], pulled: list[int]) -> AsyncIterator[bytes]:
    for chunk in chunks:
        pulled.append(len(chunk))
        yield chunk


async def _drain(
    chunks: list[bytes], pulled: list[int], policy: UploadPolicy = POLICY
) -> tuple[bytes, UploadObservation]:
    observation = UploadObservation()
    received = b"".join(
        [chunk async for chunk in checked_chunks(_stream(chunks, pulled), policy, observation)]
    )
    return received, observation


def test_an_oversized_stream_is_cut_as_soon_as_it_passes_the_limit() -> None:
    pulled: list[int] = []
    # Far more is on offer than the limit: the check must stop reading, not read it all.
    chunks = [PNG_HEAD + b"\x00" * 600] + [b"\x00" * 600] * 1000

    with pytest.raises(UploadRefused) as refused:
        asyncio.run(_drain(chunks, pulled))

    assert refused.value.reason == TOO_LARGE
    assert len(pulled) == 2


def test_a_stream_of_a_type_the_policy_refuses_passes_no_byte_on() -> None:
    passed: list[bytes] = []

    async def run() -> None:
        observation = UploadObservation()
        stream = _stream([b"MZ\x90\x00" * 100], [])
        async for chunk in checked_chunks(stream, POLICY, observation):
            passed.append(chunk)

    with pytest.raises(UploadRefused) as refused:
        asyncio.run(run())

    assert refused.value.reason == TYPE_NOT_ALLOWED
    assert passed == []


def test_a_stream_the_policy_allows_passes_whole_and_says_its_type() -> None:
    chunks = [PNG_HEAD[:4], PNG_HEAD[4:] + b"abc", b"def"]

    received, observation = asyncio.run(_drain(chunks, []))

    assert received == b"".join(chunks)
    assert observation.detected_type == PNG
    assert observation.received == len(received)


def test_a_type_outside_the_policy_is_refused_even_when_it_is_a_known_one() -> None:
    only_pdf = UploadPolicy(max_size=1000, types=frozenset({PDF}), transfer="api")

    with pytest.raises(UploadRefused) as refused:
        asyncio.run(_drain([PNG_HEAD], [], only_pdf))

    assert refused.value.reason == TYPE_NOT_ALLOWED


def test_an_empty_stream_is_refused() -> None:
    with pytest.raises(UploadRefused):
        asyncio.run(_drain([], []))


def test_the_staging_key_names_the_policy_and_is_never_the_final_key() -> None:
    final = "org/a/b"
    staging = staging_key_of("video", final)

    assert staging != final
    assert policy_of_staging_key(staging) == "video"
    assert policy_of_staging_key(final) is None
    assert policy_of_staging_key("staging/x") is None


def test_the_download_header_is_an_attachment_with_a_safe_name() -> None:
    header = content_disposition('re"port;\\\né.pdf')

    assert header.startswith("attachment; filename=")
    assert '"\n' not in header
    assert "\n" not in header
    assert "filename*=UTF-8''" in header
    assert "%C3%A9" in header
