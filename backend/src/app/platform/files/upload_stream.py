"""The checks an upload gets while its bytes stream in (ADR-0058).

The size is counted as the bytes arrive, so an oversized upload is cut mid-stream and the
announced `Content-Length` is never trusted. The type is read from the first bytes, before any
byte reaches storage: a refused type writes nothing. Storage's own `write` leaves nothing at the
key when its stream fails, so a refusal leaves no object.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from app.platform.files.content_type import HEAD_SIZE, detect_type
from app.platform.files.policies import UploadPolicy


class UploadRefused(Exception):  # noqa: N818 - a signal that crosses `FileStorage.write`, caught by its caller
    """The stream broke a limit; `reason` says which. Raised only inside the checked stream."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


TOO_LARGE = "too_large"
TYPE_NOT_ALLOWED = "type_not_allowed"


@dataclass
class UploadObservation:
    """What the stream saw, filled in as it runs: the type and the bytes passed on so far."""

    detected_type: str | None = None
    received: int = field(default=0)


async def checked_chunks(
    chunks: AsyncIterator[bytes], policy: UploadPolicy, observation: UploadObservation
) -> AsyncIterator[bytes]:
    """Pass the chunks on, refusing a stream over the limit or of a type the policy does not allow."""
    head = b""
    buffered: list[bytes] = []
    async for chunk in chunks:
        _count(observation, len(chunk), policy)
        if observation.detected_type is None:
            buffered.append(chunk)
            head += chunk
            if len(head) < HEAD_SIZE:
                continue
            _detect(head, policy, observation)
            for held in buffered:
                yield held
            buffered = []
        else:
            yield chunk
    if observation.detected_type is None:
        _detect(head, policy, observation)
        for held in buffered:
            yield held


def _count(observation: UploadObservation, size: int, policy: UploadPolicy) -> None:
    observation.received += size
    if observation.received > policy.max_size:
        raise UploadRefused(TOO_LARGE)


def _detect(head: bytes, policy: UploadPolicy, observation: UploadObservation) -> None:
    detected = detect_type(head)
    if detected is None or detected not in policy.types:
        raise UploadRefused(TYPE_NOT_ALLOWED)
    observation.detected_type = detected
