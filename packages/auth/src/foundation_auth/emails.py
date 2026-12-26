"""The normalized form of an email address, as `contract/stored-formats.md` writes it.

Applied before every comparison and every write: an address is stored and compared in this form,
and every email goes to it, never to the submitted text. The function is pure.
"""

import unicodedata
from typing import Final

# The characters Unicode gives the property `White_Space`, by code point. Python's `str.strip`
# also removes U+001C to U+001F, which the stored format keeps, so the set is written out.
WHITE_SPACE_CODE_POINTS: Final = (
    *range(0x09, 0x0E),
    0x20,
    0x85,
    0xA0,
    0x1680,
    *range(0x2000, 0x200B),
    0x2028,
    0x2029,
    0x202F,
    0x205F,
    0x3000,
)
WHITE_SPACE: Final = "".join(chr(code) for code in WHITE_SPACE_CODE_POINTS)
MAX_ADDRESS_BYTES: Final = 254


def normalize_email(submitted: str) -> str | None:
    """The stored form of `submitted`, or `None` when it is no address the format accepts.

    The steps are those of the stored format, in order: trim, NFC, full lowercase mapping, NFC
    again, then the shape (exactly one `@`, something on each side, at most 254 bytes). A text that
    UTF-8 cannot write, as a command line gives for undecodable bytes, is no address.
    """
    trimmed = submitted.strip(WHITE_SPACE)
    lowered = unicodedata.normalize("NFC", unicodedata.normalize("NFC", trimmed).lower())
    local, separator, domain = lowered.partition("@")
    if not separator or not local or not domain or "@" in domain:
        return None
    try:
        encoded = lowered.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return lowered if len(encoded) <= MAX_ADDRESS_BYTES else None
