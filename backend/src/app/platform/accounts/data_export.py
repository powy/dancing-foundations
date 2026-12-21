"""The data export of an account: its task, and what the routes say of it (C08, ADR-0052, ADR-0077).

The export is an account file with the purpose `export` (ADR-0055): `pending` while the task
generates the archive, `ready` once it is stored, `deleting` when it is replaced, expired or
given up. The routes (`export_routes.py`) write the `pending` row and queue the task in one
transaction; the handler is in `app.workflows.data_export`, since the archive also holds the
features' data. This module declares the task and the shapes both sides share.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.platform.tasks.api import TaskDefinition

ExportState = Literal["generating", "ready"]
ARCHIVE_TYPE = "application/zip"
ARCHIVE_NAME = "data-export.zip"


class GenerateDataExportArguments(BaseModel):
    """The job carries identifiers only: what to export is read again when it runs (ADR-0052)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: uuid.UUID
    # The `files` row of the export, `pending` until the archive is stored.
    file_id: uuid.UUID
    # Links the two audit events of the export, its request and its outcome (ADR-0077).
    operation_id: uuid.UUID


GENERATE_DATA_EXPORT = TaskDefinition(
    name="platform.accounts.generate_data_export", arguments=GenerateDataExportArguments
)
