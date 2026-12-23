"""What the rest of the application uses of the files (ADR-0003)."""

from app.platform.files import tasks  # noqa: F401 - registers the file consistency tasks
from app.platform.files.consistency import OrphanReport, reconcile_storage
from app.platform.files.models import (
    ATTACHMENT,
    DELETING,
    EXPORT,
    PENDING,
    READY,
    File,
    storage_key_of,
)
from app.platform.files.policies import UPLOAD_POLICIES, UploadPolicy
from app.platform.files.routes import (
    STORAGE_PATH,
    content_disposition,
    router,
    storage_of,
    storage_router,
)
from app.platform.files.service import (
    FileNotInState,
    abandon_account_file,
    create_pending,
    delete_files_of_account,
    delete_files_of_organization,
    mark_account_files_deleting,
    mark_deleting,
    mark_many_deleting,
    mark_ready,
    read_file,
    read_latest_account_file,
    read_ready_files,
    touch_ready_file,
)
from app.platform.files.setup import create_storage
from app.platform.files.transfers import Download, open_account_download, open_download
from app.platform.files.transfers import Forbidden as DownloadForbidden
from app.platform.files.transfers import NotFound as DownloadNotFound

__all__ = [
    "ATTACHMENT",
    "DELETING",
    "EXPORT",
    "PENDING",
    "OrphanReport",
    "STORAGE_PATH",
    "READY",
    "UPLOAD_POLICIES",
    "Download",
    "DownloadForbidden",
    "DownloadNotFound",
    "content_disposition",
    "open_account_download",
    "open_download",
    "storage_of",
    "File",
    "FileNotInState",
    "UploadPolicy",
    "abandon_account_file",
    "create_storage",
    "create_pending",
    "delete_files_of_account",
    "delete_files_of_organization",
    "mark_account_files_deleting",
    "mark_deleting",
    "mark_many_deleting",
    "mark_ready",
    "read_file",
    "read_latest_account_file",
    "read_ready_files",
    "touch_ready_file",
    "reconcile_storage",
    "router",
    "storage_key_of",
    "storage_router",
]
