"""The routes of file transfers, under `/api/orgs/{organization_id}/files` (ADR-0058, ADR-0054).

The two-step upload: `POST` announces a file and answers where to send its bytes; the bytes go to
that address (`PUT .../content` in API mode, a signed address in direct mode); `POST .../complete`
says the upload is over, in both modes. A download goes through the API, with the permission
checked on every request.

Served bytes never run in the application's origin (ADR-0055): the file is always an attachment,
the type is the detected one and `nosniff` is set; the application-wide content security policy applies too.
The signed address of the local implementation (`PUT /api/storage/{key}`) is the last route here:
it is how direct mode works on disk with no bucket, and it asks for no session, the signature
being its proof.
"""

import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal, assert_never
from urllib.parse import quote

from fastapi import Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.clock import format_instant, utc_now
from app.core.config import Settings
from app.core.contract_route import api_router
from app.core.current_session import NO_STORE
from app.core.problem_codes import (
    CONFLICT,
    FIELD_INVALID,
    FORBIDDEN,
    NOT_FOUND,
    PAYLOAD_TOO_LARGE,
    SERVICE_UNAVAILABLE,
    STORAGE_QUOTA_REACHED,
    UNAUTHENTICATED,
    UNSUPPORTED_MEDIA_TYPE,
    VALIDATION_FAILED,
)
from app.core.problem_model import NoParams
from app.core.problem_openapi import problem_responses
from app.core.problems import FieldError, ProblemError, build_problem_response, problem
from app.core.request_id import current_request_id
from app.core.storage import FileStorage, LocalFileStorage, verify_signed_url
from app.core.unit_of_work import engine_of
from app.platform.files import transfers
from app.platform.files.models import DISPLAY_NAME_MAX_LENGTH
from app.platform.files.policies import UPLOAD_POLICIES, UploadPolicy
from app.platform.files.quota import (
    StorageLimits,
    StorageQuotaReached,
    TooManyPendingUploads,
)
from app.platform.files.upload_stream import (
    TOO_LARGE,
    UploadObservation,
    UploadRefused,
)
from app.platform.organizations.api import OrganizationContext, require_organization_context

router = api_router()
storage_router = api_router()

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
# PostgreSQL text cannot hold a NUL character; a name is what a person typed, without the spaces around it.
FileName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=DISPLAY_NAME_MAX_LENGTH,
        pattern=r"^[^\x00]*$",
    ),
]
_PRIVATE = {"Cache-Control": {"description": "`private, no-store`.", "schema": {"type": "string"}}}
STORAGE_PATH = "/api/storage"
MAX_TYPE_LENGTH = 255


class UploadRequest(BaseModel):
    """What a person announces: the use, the file's name, its size and its type."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy: Annotated[
        str,
        StringConstraints(pattern=r"^[a-z][a-z_]*$", max_length=64),
        Field(description="The use of the file, which fixes its limits and its transfer."),
    ]
    name: FileName
    size_bytes: Annotated[int, Field(ge=0, description="The announced size; checked again.")]
    type: Annotated[
        str,
        StringConstraints(max_length=MAX_TYPE_LENGTH),
        Field(description="The announced media type; the detected one is what is kept."),
    ]


class UploadResponse(BaseModel):
    """Where and how to send the bytes of the file just announced."""

    model_config = ConfigDict(frozen=True)

    file_id: uuid.UUID
    upload_url: str
    method: str
    headers: dict[str, str]


class FileResponse(BaseModel):
    """A published file."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    name: str
    size_bytes: int
    type: str
    created_at: Instant


def _file(view: transfers.FileView) -> FileResponse:
    return FileResponse(
        id=view.id,
        name=view.name,
        size_bytes=view.size_bytes,
        type=view.type,
        created_at=format_instant(view.created_at),
    )


def storage_of(request: Request) -> FileStorage:
    """The storage the application opened at start, or the `503` of a process with none."""
    storage: FileStorage | None = getattr(request.app.state, "storage", None)
    if storage is None:
        raise ProblemError(SERVICE_UNAVAILABLE, headers=NO_STORE)
    return storage


def policies_of(request: Request) -> dict[str, UploadPolicy]:
    """The upload policies: the project's, unless the application was given others."""
    policies: dict[str, UploadPolicy] = getattr(
        request.app.state, "upload_policies", UPLOAD_POLICIES
    )
    return policies


def storage_limits_of(request: Request) -> StorageLimits:
    """What each organization may store, from the settings the application started with."""
    settings: Settings = request.app.state.settings
    return StorageLimits(
        max_bytes=settings.storage_max_bytes_per_organization,
        max_pending_uploads=settings.storage_max_pending_uploads_per_organization,
    )


Storage = Annotated[FileStorage, Depends(storage_of)]
Context = Annotated[OrganizationContext, Depends(require_organization_context)]


def _refusal(
    outcome: transfers.NotFound
    | transfers.Forbidden
    | transfers.UploadClosed
    | transfers.NotReceived
    | transfers.TooLarge
    | transfers.TypeNotAllowed
    | transfers.UnknownPolicy
    | StorageQuotaReached
    | TooManyPendingUploads,
) -> Response:
    """The answer to an outcome that is not a success."""
    match outcome:
        case transfers.NotFound():
            return problem(NOT_FOUND, headers=NO_STORE)
        case transfers.Forbidden():
            return problem(FORBIDDEN, headers=NO_STORE)
        case transfers.UploadClosed() | transfers.NotReceived() | TooManyPendingUploads():
            return problem(CONFLICT, headers=NO_STORE)
        case StorageQuotaReached():
            return problem(STORAGE_QUOTA_REACHED, headers=NO_STORE)
        case transfers.TooLarge():
            return problem(PAYLOAD_TOO_LARGE, headers=NO_STORE)
        case transfers.TypeNotAllowed():
            return problem(UNSUPPORTED_MEDIA_TYPE, headers=NO_STORE)
        case transfers.UnknownPolicy():
            error = FieldError(location=("body", "policy"), code=FIELD_INVALID.code, params={})
            return build_problem_response(
                VALIDATION_FAILED,
                NoParams(),
                errors=(error,),
                request_id=current_request_id.get(),
                headers=NO_STORE,
            )
        case unreachable:
            assert_never(unreachable)


@router.post(
    "/api/orgs/{organization_id}/files",
    operation_id="files_start_upload",
    status_code=201,
    response_model=UploadResponse,
    responses={
        201: {
            "description": "The file is announced; send its bytes to `upload_url`.",
            "headers": _PRIVATE,
        },
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            VALIDATION_FAILED,
            CONFLICT,
            STORAGE_QUOTA_REACHED,
            PAYLOAD_TOO_LARGE,
            UNSUPPORTED_MEDIA_TYPE,
            SERVICE_UNAVAILABLE,
        ),
    },
)
async def files_start_upload(
    body: UploadRequest, request: Request, response: Response, context: Context, storage: Storage
) -> UploadResponse | Response:
    outcome = await transfers.start_upload(
        engine_of(request),
        storage,
        context,
        policies_of(request),
        policy_name=body.policy,
        display_name=body.name,
        announced_size=body.size_bytes,
        announced_type=body.type,
        limits=storage_limits_of(request),
        now=utc_now(),
        base_path=_public_base(request),
    )
    if not isinstance(outcome, transfers.UploadInstructions):
        return _refusal(outcome)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    response.headers["Location"] = f"/api/orgs/{context.organization_id}/files/{outcome.file_id}"
    return UploadResponse(
        file_id=outcome.file_id,
        upload_url=outcome.upload_url,
        method=outcome.method,
        headers=dict(outcome.headers),
    )


def _public_base(request: Request) -> str:
    """The address the application is reached at, with no path: empty when none is configured."""
    public_url: str | None = request.app.state.settings.public_url
    return "" if public_url is None else public_url


_BINARY_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


@router.put(
    "/api/orgs/{organization_id}/files/{file_id}/content",
    operation_id="files_upload_content",
    response_model=FileResponse,
    openapi_extra=_BINARY_BODY,
    responses={
        200: {"description": "The content is stored and the file is ready.", "headers": _PRIVATE},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            VALIDATION_FAILED,
            CONFLICT,
            STORAGE_QUOTA_REACHED,
            PAYLOAD_TOO_LARGE,
            UNSUPPORTED_MEDIA_TYPE,
            SERVICE_UNAVAILABLE,
        ),
    },
)
async def files_upload_content(
    file_id: uuid.UUID, request: Request, response: Response, context: Context, storage: Storage
) -> FileResponse | Response:
    # The raw stream, counted as it arrives: the body is never written to disk by the framework first.
    outcome = await transfers.receive_content(
        engine_of(request),
        storage,
        context,
        policies_of(request),
        file_id=file_id,
        chunks=request.stream(),
        limits=storage_limits_of(request),
        now=utc_now(),
    )
    if not isinstance(outcome, transfers.FileView):
        return _refusal(outcome)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return _file(outcome)


@router.post(
    "/api/orgs/{organization_id}/files/{file_id}/complete",
    operation_id="files_complete_upload",
    response_model=FileResponse,
    responses={
        200: {"description": "The file is ready.", "headers": _PRIVATE},
        **problem_responses(
            UNAUTHENTICATED,
            NOT_FOUND,
            FORBIDDEN,
            VALIDATION_FAILED,
            CONFLICT,
            STORAGE_QUOTA_REACHED,
            PAYLOAD_TOO_LARGE,
            UNSUPPORTED_MEDIA_TYPE,
            SERVICE_UNAVAILABLE,
        ),
    },
)
async def files_complete_upload(
    file_id: uuid.UUID, request: Request, response: Response, context: Context, storage: Storage
) -> FileResponse | Response:
    outcome = await transfers.complete_upload(
        engine_of(request),
        storage,
        context,
        policies_of(request),
        file_id=file_id,
        limits=storage_limits_of(request),
        now=utc_now(),
    )
    if not isinstance(outcome, transfers.FileView):
        return _refusal(outcome)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return _file(outcome)


@router.get(
    "/api/orgs/{organization_id}/files/{file_id}",
    operation_id="files_get",
    response_model=FileResponse,
    responses={
        200: {"description": "The file.", "headers": _PRIVATE},
        **problem_responses(UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED),
    },
)
async def files_get(
    file_id: uuid.UUID, request: Request, response: Response, context: Context
) -> FileResponse | Response:
    outcome = await transfers.read_view(engine_of(request), context, file_id)
    if not isinstance(outcome, transfers.FileView):
        return _refusal(outcome)
    response.headers["Cache-Control"] = NO_STORE["Cache-Control"]
    return _file(outcome)


def content_disposition(name: str) -> str:
    """An attachment header for a file name: a safe ASCII fallback, and the real name as RFC 5987 says."""
    fallback = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\;/' else "_" for c in name
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


@router.get(
    "/api/orgs/{organization_id}/files/{file_id}/content",
    operation_id="files_download",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The file's bytes, always as an attachment.",
            "headers": _PRIVATE,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        **problem_responses(
            UNAUTHENTICATED, NOT_FOUND, FORBIDDEN, VALIDATION_FAILED, SERVICE_UNAVAILABLE
        ),
    },
)
async def files_download(
    file_id: uuid.UUID, request: Request, context: Context, storage: Storage
) -> Response:
    outcome = await transfers.open_download(engine_of(request), storage, context, file_id)
    if not isinstance(outcome, transfers.Download):
        return _refusal(outcome)
    return StreamingResponse(
        outcome.chunks,
        media_type=outcome.file.type,
        headers={
            "Content-Length": str(outcome.file.size_bytes),
            "Content-Disposition": content_disposition(outcome.file.name),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": NO_STORE["Cache-Control"],
        },
    )


@storage_router.put(
    STORAGE_PATH + "/{key:path}",
    operation_id="storage_signed_upload",
    status_code=204,
    include_in_schema=False,
)
async def storage_signed_upload(  # noqa: PLR0913 - the parts of a signed URL, each a declared parameter
    key: str,
    request: Request,
    expires: Annotated[int, Query()],
    signature: Annotated[str, Query(max_length=128)],
    method: Annotated[Literal["PUT"], Query()] = "PUT",
) -> Response:
    """The address a direct upload on local disk points to: the signature is the only proof.

    The key names the policy, so the size limit still cuts the stream; the type is checked when
    the upload is completed, as in every direct upload. With another storage, a direct upload
    goes to that storage's own signed address and this one does not exist: the signing secret
    has a published value outside production, so it must never write into a bucket.
    """
    secret = request.app.state.settings.storage_signing_secret_bytes()
    storage: FileStorage | None = getattr(request.app.state, "storage", None)
    if storage is None or secret is None:
        return problem(SERVICE_UNAVAILABLE, headers=NO_STORE)
    if not isinstance(storage, LocalFileStorage):
        return problem(NOT_FOUND, headers=NO_STORE)
    if not verify_signed_url(secret, key, "PUT", expires, signature, utc_now()):
        return problem(NOT_FOUND, headers=NO_STORE)
    policy_name = transfers.policy_of_staging_key(key)
    policy = policies_of(request).get(policy_name or "")
    if policy is None:
        return problem(NOT_FOUND, headers=NO_STORE)
    observation = UploadObservation()
    try:
        await storage.write(key, _counted(request, policy, observation))
    except UploadRefused as refused:
        # Only the size can be refused here: the type is read from the first bytes at completion.
        assert refused.reason == TOO_LARGE  # noqa: S101
        return problem(PAYLOAD_TOO_LARGE, headers=NO_STORE)
    return Response(status_code=204, headers=NO_STORE)


async def _counted(
    request: Request, policy: UploadPolicy, observation: UploadObservation
) -> AsyncIterator[bytes]:
    """The body of a signed upload, cut when it passes the policy's size."""
    async for chunk in request.stream():
        observation.received += len(chunk)
        if observation.received > policy.max_size:
            raise UploadRefused(TOO_LARGE)
        yield chunk
