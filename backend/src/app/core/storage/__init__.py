"""File storage: the interface business code talks to, and its implementations (ADR-0055)."""

from app.core.storage.interface import (
    FileNotFoundInStorage,
    FileStorage,
    InvalidStorageKey,
    StoredObject,
    validate_key,
    validate_prefix,
)
from app.core.storage.local import LocalFileStorage, verify_signed_url
from app.core.storage.s3 import S3FileStorage, make_s3_store

__all__ = [
    "FileNotFoundInStorage",
    "FileStorage",
    "InvalidStorageKey",
    "LocalFileStorage",
    "S3FileStorage",
    "StoredObject",
    "make_s3_store",
    "validate_key",
    "validate_prefix",
    "verify_signed_url",
]
