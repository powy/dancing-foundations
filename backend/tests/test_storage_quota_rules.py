"""The rules of an organization's storage quota, with no database (ADR-0055)."""

import pytest

from app.platform.files.quota import (
    StorageLimits,
    StorageQuotaReached,
    StorageUse,
    TooManyPendingUploads,
    refusal_of_new_upload,
    refusal_of_publication,
)

LIMITS = StorageLimits(max_bytes=1000, max_pending_uploads=2)


@pytest.mark.parametrize(
    ("use", "announced_size_bytes", "expected"),
    [
        (StorageUse(used_bytes=0, pending_uploads=0), 1000, None),
        (StorageUse(used_bytes=600, pending_uploads=1), 400, None),
        (StorageUse(used_bytes=600, pending_uploads=1), 401, StorageQuotaReached()),
        (StorageUse(used_bytes=0, pending_uploads=2), 1, TooManyPendingUploads()),
        # Both limits: the quota is told, which finishing the open uploads would not lift.
        (StorageUse(used_bytes=1000, pending_uploads=2), 1, StorageQuotaReached()),
        # The limit was lowered under what is stored: nothing more starts.
        (StorageUse(used_bytes=1500, pending_uploads=0), 0, StorageQuotaReached()),
    ],
)
def test_an_upload_starts_only_within_both_limits(
    use: StorageUse,
    announced_size_bytes: int,
    expected: StorageQuotaReached | TooManyPendingUploads | None,
) -> None:
    assert refusal_of_new_upload(use, LIMITS, announced_size_bytes) == expected


@pytest.mark.parametrize(
    ("used_by_others", "size_bytes", "expected"),
    [(600, 400, None), (600, 401, StorageQuotaReached())],
)
def test_a_stored_file_is_published_only_within_the_quota(
    used_by_others: int, size_bytes: int, expected: StorageQuotaReached | None
) -> None:
    # The open uploads of the others never hold back a file that is already stored.
    others = StorageUse(used_bytes=used_by_others, pending_uploads=5)

    assert refusal_of_publication(others, LIMITS, size_bytes) == expected
