"""The routes of the data export of an account (C08, ADR-0058, ADR-0070, ADR-0077).

`POST /api/account/export` asks for the export: in one transaction it writes the `pending` file
of the archive, the audit event `export.requested` and the task that generates it, and answers
`202`. `GET /api/account/export` says where it stands (`generating`, or `ready` with its expiry),
and `GET /api/account/export/download` sends the archive after a recent proof of identity. An
export expires 7 days after it was generated; the download refuses it from then, whether or not
the purge has run (ADR-0079).

Every route is the account's own: it is read through the session's account and never through an
organization, so another account, or the owner of an organization the person belongs to, finds
nothing. A blocked account has no session, so none of these routes answers it.
"""

import datetime as dt
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.responses import StreamingResponse
from foundation_auth.reauthentication import CurrentSession
from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import format_instant, utc_now
from app.core.contract_route import api_router
from app.core.current_session import no_session_headers
from app.core.identifiers import new_identifier
from app.core.problem_codes import (
    CONFLICT,
    NOT_FOUND,
    REAUTHENTICATION_REQUIRED,
    SERVICE_UNAVAILABLE,
    UNAUTHENTICATED,
)
from app.core.problem_openapi import problem_responses
from app.core.problems import ProblemError, problem
from app.core.retention import EXPORT_RETENTION
from app.core.unit_of_work import RollBack, engine_of, unit_of_work
from app.platform.accounts.data_export import (
    ARCHIVE_NAME,
    ARCHIVE_TYPE,
    GENERATE_DATA_EXPORT,
    ExportState,
    GenerateDataExportArguments,
)
from app.platform.accounts.recent_authentication import (
    NO_STORE,
    require_recent_authentication,
    require_session,
)
from app.platform.audit.api import (
    EXPORT_FAILED,
    EXPORT_REQUESTED,
    ExportFailureDetails,
    NoDetails,
    Target,
    account_actor,
    record_event,
)
from app.platform.files.api import (
    EXPORT,
    PENDING,
    READY,
    Download,
    File,
    abandon_account_file,
    content_disposition,
    create_pending,
    mark_account_files_deleting,
    open_account_download,
    read_latest_account_file,
    storage_of,
)
from app.platform.organizations.api import read_personal_organization_id
from app.platform.tasks.api import AlreadyQueued, enqueue

# No release flag, like sign-in: these need a session.
router = api_router()

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
_PRIVATE = {"Cache-Control": {"description": "`no-store`.", "schema": {"type": "string"}}}
# An export still `pending` this long after its request, with no job waiting, is taken for lost.
STALE_EXPORT = dt.timedelta(hours=1)


class ExportResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: ExportState
    requested_at: Instant
    # Set once the archive is stored: the instant from which the download is refused.
    expires_at: Instant | None
    size_bytes: int | None


def _view_of(stored: File) -> ExportResponse:
    """What the caller sees of an export file: `pending` is generating, `ready` can be downloaded."""
    if stored.state == READY:
        return ExportResponse(
            state="ready",
            requested_at=format_instant(stored.created_at),
            expires_at=format_instant(stored.updated_at + EXPORT_RETENTION),
            size_bytes=stored.size_bytes,
        )
    return ExportResponse(
        state="generating",
        requested_at=format_instant(stored.created_at),
        expires_at=None,
        size_bytes=None,
    )


@router.post(
    "/api/account/export",
    operation_id="account_export_request",
    status_code=202,
    responses={
        202: {"description": "The export is being generated.", "headers": _PRIVATE},
        # 409: an export is already being generated. 503: no file storage is configured.
        **problem_responses(UNAUTHENTICATED, CONFLICT, SERVICE_UNAVAILABLE),
    },
)
async def account_export_request(
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> ExportResponse:
    """Ask for the export of the account's data; one at a time, a ready one is replaced."""
    storage_of(request)  # the archive has nowhere to go without storage: refuse before writing
    now = utc_now()
    operation_id = new_identifier()
    file_id = new_identifier()
    created: File | None = None
    async with unit_of_work(engine_of(request)) as session:
        personal = await read_personal_organization_id(session, current.account_id)
        if personal is None:
            raise ProblemError(
                UNAUTHENTICATED, headers=no_session_headers(request.app.state.settings)
            )
        # An export being generated is never doubled: the task's queueing key says so atomically.
        queued = await enqueue(
            session,
            GENERATE_DATA_EXPORT,
            GenerateDataExportArguments(
                account_id=current.account_id, file_id=file_id, operation_id=operation_id
            ),
            lock=str(current.account_id),
            queueing_lock=str(current.account_id),
        )
        pending = await read_latest_account_file(
            session, account_id=current.account_id, purpose=EXPORT, states=(PENDING,)
        )
        if isinstance(queued, AlreadyQueued):
            raise RollBack
        if pending is not None:
            # No job is waiting, yet a file is `pending`: a running one, or one that never finished
            # (a worker killed, a job stalled). Only one that is old enough to be the second is
            # given up, so the person is not locked out until the cleanup of stale uploads.
            if now - pending.created_at < STALE_EXPORT:
                raise RollBack
            abandoned = await abandon_account_file(
                session, file_id=pending.id, account_id=current.account_id, now=now
            )
            # The old run may have delivered in the meantime: then nothing was given up.
            if abandoned is not None:
                await record_event(
                    session,
                    EXPORT_FAILED,
                    account_actor(current.account_id),
                    personal,
                    Target("account", current.account_id),
                    ExportFailureDetails(reason="interrupted"),
                    now,
                    None,
                )
        await mark_account_files_deleting(
            session, account_id=current.account_id, purpose=EXPORT, now=now
        )
        created = await create_pending(
            session,
            file_id=file_id,
            organization_id=personal,
            purpose=EXPORT,
            account_id=current.account_id,
            display_name=ARCHIVE_NAME,
        )
        await record_event(
            session,
            EXPORT_REQUESTED,
            account_actor(current.account_id),
            personal,
            Target("account", current.account_id),
            NoDetails(),
            now,
            operation_id,
        )
    if created is None:
        raise ProblemError(CONFLICT, headers=NO_STORE)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return _view_of(created)


@router.get(
    "/api/account/export",
    operation_id="account_export_get",
    responses={
        200: {"description": "Where the export stands.", "headers": _PRIVATE},
        # 404: none was asked for, it was given up or it has expired.
        **problem_responses(UNAUTHENTICATED, NOT_FOUND),
    },
)
async def account_export_get(
    request: Request,
    response: Response,
    current: Annotated[CurrentSession, Depends(require_session)],
) -> ExportResponse:
    """The account's current export, or `404` when there is none to show."""
    async with unit_of_work(engine_of(request)) as session:
        stored = await read_latest_account_file(
            session, account_id=current.account_id, purpose=EXPORT, states=(PENDING, READY)
        )
    view = None if stored is None else _view_of(stored)
    # Expiry is decided here, from the clock, whatever the purge has done (ADR-0079).
    if view is None or (
        view.expires_at is not None and view.expires_at <= format_instant(utc_now())
    ):
        raise ProblemError(NOT_FOUND, headers=NO_STORE)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return view


@router.get(
    "/api/account/export/download",
    operation_id="account_export_download",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The archive, always as an attachment.",
            "headers": _PRIVATE,
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        },
        **problem_responses(
            UNAUTHENTICATED, REAUTHENTICATION_REQUIRED, NOT_FOUND, SERVICE_UNAVAILABLE
        ),
    },
)
async def account_export_download(
    request: Request,
    current: Annotated[CurrentSession, Depends(require_recent_authentication)],
) -> Response:
    """Send the archive of the account's own export, unless there is none ready or it expired."""
    outcome = await open_account_download(
        engine_of(request),
        storage_of(request),
        account_id=current.account_id,
        purpose=EXPORT,
        valid_for=EXPORT_RETENTION,
        now=utc_now(),
    )
    if not isinstance(outcome, Download):
        return problem(NOT_FOUND, headers=NO_STORE)
    return StreamingResponse(
        outcome.chunks,
        media_type=ARCHIVE_TYPE,
        headers={
            "Content-Length": str(outcome.file.size_bytes),
            "Content-Disposition": content_disposition(ARCHIVE_NAME),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": NO_STORE["Cache-Control"],
        },
    )
