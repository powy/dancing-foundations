"""The file storage the settings name, for every process that needs one (ADR-0057).

The API opens it at start; the worker's file tasks and the `storage_check` command open it the
same way, so all three speak to the same place.
"""

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.storage import FileStorage, LocalFileStorage
from app.platform.files.routes import STORAGE_PATH


def create_storage(settings: Settings) -> FileStorage | None:
    """The file storage the settings name, or `None` when none is set: the file routes then answer 503.

    Only the local disk is chosen by settings so far; the S3 implementation exists and waits for
    its own settings (ADR-0057).
    """
    secret = settings.storage_signing_secret_bytes()
    if settings.storage_directory is None or secret is None:
        return None
    return LocalFileStorage(
        settings.storage_directory,
        secret,
        f"{settings.public_url or ''}{STORAGE_PATH}",
        utc_now,
    )
