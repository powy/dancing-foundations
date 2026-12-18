"""The type of a file, read from its first bytes, never from what the client says (ADR-0055).

A closed list of signatures: only what a policy can allow is recognized, and anything else is
`None`. Pure functions; the callers read the first bytes.
"""

from app.platform.files.policies import GIF, JPEG, PDF, PNG, TEXT, WEBP

# Enough for every signature, and for a text to show its nature.
HEAD_SIZE = 2048

_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", PDF),
    (b"\x89PNG\r\n\x1a\n", PNG),
    (b"\xff\xd8\xff", JPEG),
    (b"GIF87a", GIF),
    (b"GIF89a", GIF),
)


def detect_type(head: bytes) -> str | None:
    """The type the first bytes show, or `None` when they show none of the known ones."""
    for signature, detected in _SIGNATURES:
        if head.startswith(signature):
            return detected
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return WEBP
    return TEXT if _is_text(head) else None


def _is_text(head: bytes) -> bool:
    """UTF-8 with no NUL or control character other than the usual white space; may end mid-character."""
    if not head:
        return False
    try:
        decoded = head.decode("utf-8")
    except UnicodeDecodeError as error:
        # A head cut in the middle of a character is still text.
        if error.start < len(head) - 3:
            return False
        decoded = head[: error.start].decode("utf-8")
    return all(character in "\t\n\r" or ord(character) >= 32 for character in decoded)
