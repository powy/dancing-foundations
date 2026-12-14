"""The one place that makes identifiers (ADR-0084)."""

import uuid


def new_identifier() -> uuid.UUID:
    """Return a version 7 identifier: it encodes roughly when it was made, which keeps indexes compact."""
    return uuid.uuid7()


def new_random_identifier() -> uuid.UUID:
    """Return a version 4 identifier, for a table whose identifiers must not encode a time."""
    return uuid.uuid4()  # noqa: TID251
