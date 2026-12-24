"""What an organization's files may weigh together, and how many uploads it may have open (ADR-0055).

The rules only: what is used and the limits come in as arguments, and the caller reads the first
under the organization's lock, in the transaction that then writes (ADR-0069).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class StorageLimits:
    """The limits of one organization, from the settings."""

    max_bytes: int
    max_pending_uploads: int


@dataclass(frozen=True)
class StorageUse:
    """What an organization uses: a `ready` file by its size, a `pending` one by what it announced."""

    used_bytes: int
    pending_uploads: int


@dataclass(frozen=True)
class StorageQuotaReached:
    """The file would take the organization's files over their limit in bytes."""


@dataclass(frozen=True)
class TooManyPendingUploads:
    """The organization has as many uploads announced and not finished as it may."""


def refusal_of_new_upload(
    use: StorageUse, limits: StorageLimits, announced_size_bytes: int
) -> StorageQuotaReached | TooManyPendingUploads | None:
    """Why one more upload of `announced_size_bytes` may not start, or `None` when it may.

    The quota is told first: finishing the open uploads would not lift it.
    """
    if use.used_bytes + announced_size_bytes > limits.max_bytes:
        return StorageQuotaReached()
    if use.pending_uploads >= limits.max_pending_uploads:
        return TooManyPendingUploads()
    return None


def refusal_of_publication(
    use_by_others: StorageUse, limits: StorageLimits, size_bytes: int
) -> StorageQuotaReached | None:
    """Why a stored file of `size_bytes` may not become `ready` beside the others, or `None`."""
    if use_by_others.used_bytes + size_bytes > limits.max_bytes:
        return StorageQuotaReached()
    return None
