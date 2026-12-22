"""What each use of files allows: the size limit, the types and the transfer mode (ADR-0058).

The policy is chosen on the server, per use. The client names a use at the first step and never
a limit, a type list or a mode; the policy's name is stored on the `pending` row, so every later
step reads the same policy again. A project adding a use declares one here: with the mode
`direct` it needs no new route and no frontend change.
"""

from dataclasses import dataclass
from typing import Literal

MB = 1024 * 1024

PDF = "application/pdf"
PNG = "image/png"
JPEG = "image/jpeg"
GIF = "image/gif"
WEBP = "image/webp"
TEXT = "text/plain"

# What `content_type.detect_type` can recognize, and so all a policy can allow.
DOCUMENTS = frozenset({PDF, PNG, JPEG, GIF, WEBP, TEXT})


@dataclass(frozen=True)
class UploadLink:
    """The column of a feature's table that refers to a file's identifier."""

    table: str
    column: str


@dataclass(frozen=True)
class UploadPolicy:
    """The limits of one use: at most `max_size` bytes, of one of `types`, sent in one `transfer` mode.

    `link` names the table and column that links a `ready` file of this use to
    what owns it. A use with a link has its files that stay unlinked past the delay of the
    retention table cleaned up (ADR-0059); one with none is never cleaned up for that reason.
    """

    max_size: int
    types: frozenset[str]
    transfer: Literal["api", "direct"]
    link: UploadLink | None = None


UPLOAD_POLICIES: dict[str, UploadPolicy] = {
    "item_attachment": UploadPolicy(
        max_size=25 * MB,
        types=DOCUMENTS,
        transfer="api",
        link=UploadLink("item_attachments", "file_id"),
    ),
}
