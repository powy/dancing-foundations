"""What the rest of the application uses of the files (ADR-0003)."""

from app.platform.files import tasks  # noqa: F401 - registers the file consistency tasks
from app.platform.files.models import ATTACHMENT, DELETING, PENDING, READY, File, storage_key_of
from app.platform.files.policies import UPLOAD_POLICIES, UploadPolicy
from app.platform.files.routes import STORAGE_PATH, router, storage_router
from app.platform.files.service import (
    FileNotInState,
    create_pending,
    delete_files_of_organization,
    mark_deleting,
    mark_ready,
)
from app.platform.files.setup import create_storage

__all__ = [
    "ATTACHMENT",
    "DELETING",
    "PENDING",
    "STORAGE_PATH",
    "READY",
    "UPLOAD_POLICIES",
    "File",
    "FileNotInState",
    "UploadPolicy",
    "create_storage",
    "create_pending",
    "delete_files_of_organization",
    "mark_deleting",
    "mark_ready",
    "router",
    "storage_key_of",
    "storage_router",
]
