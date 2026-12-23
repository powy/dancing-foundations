"""The file storage the settings name, for every process that needs one (ADR-0057).

The API opens it at start; the worker's file tasks and the `storage_check` command open it the
same way, so all three speak to the same place.
"""

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.storage import FileStorage, LocalFileStorage, S3FileStorage, make_s3_store
from app.platform.files.routes import STORAGE_PATH


def create_storage(settings: Settings) -> FileStorage | None:
    """The file storage the settings name, or `None` when none is set: the file routes then answer 503.

    The bucket setting chooses S3, the folder setting the local disk; the settings refuse both at
    once, so at most one applies (ADR-0057).
    """
    bucket = settings.storage_s3_bucket
    access_key_id = settings.storage_s3_access_key_id
    secret_access_key = settings.storage_s3_secret_access_key
    if bucket is not None and access_key_id is not None and secret_access_key is not None:
        return S3FileStorage(
            make_s3_store(
                bucket=bucket,
                endpoint=settings.storage_s3_endpoint,
                region=settings.storage_s3_region,
                access_key_id=access_key_id,
                secret_access_key=secret_access_key.get_secret_value(),
            )
        )
    secret = settings.storage_signing_secret_bytes()
    if settings.storage_directory is None or secret is None:
        return None
    return LocalFileStorage(
        settings.storage_directory,
        secret,
        f"{settings.public_url or ''}{STORAGE_PATH}",
        utc_now,
    )
