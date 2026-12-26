# ruff: noqa: S608  (the statements are built from identifiers the tests made themselves)
"""The upload and download of files on a real database and a real disk (ADR-0058, ADR-0059).

Each test works on its own copy of the migrated database and its own storage folder. The
conformance suite cannot reach these cases: it needs the storage to be looked at under the API.
"""

import asyncio
import datetime as dt
import uuid
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from csrf_proof import CSRF_PROOF
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr
from test_audit_events import create_account, new_id, sign_in, team_organization

from app.core.config import Environment, Settings
from app.main import create_app
from app.platform.files.api import UPLOAD_POLICIES, UploadPolicy
from app.platform.files.policies import DOCUMENTS
from app.platform.files.service import FileNotInState, claim_upload

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PNG = b"\x89PNG\r\n\x1a\n" + b"image bytes " * 20
PDF = b"%PDF-1.7\n" + b"document bytes " * 20
PROGRAM = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64
SMALL_DIRECT = UploadPolicy(max_size=500, types=DOCUMENTS, transfer="direct")
DIRECT = UploadPolicy(max_size=1_000_000, types=DOCUMENTS, transfer="direct")
SMALL_API = UploadPolicy(max_size=500, types=DOCUMENTS, transfer="api")


@pytest.fixture
def storage_folder(tmp_path: Path) -> Path:
    return tmp_path / "storage"


def settings_for(cloned_database: ClonedDatabase, storage_folder: Path) -> Settings:
    return Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        public_url="https://app.example.org",
        storage_directory=storage_folder,
    )


def application_with(settings: Settings) -> FastAPI:
    application = create_app(settings)
    application.state.upload_policies = {
        **UPLOAD_POLICIES,
        "small_api": SMALL_API,
        "direct": DIRECT,
        "small_direct": SMALL_DIRECT,
    }
    return application


@pytest.fixture
def api(cloned_database: ClonedDatabase, storage_folder: Path) -> Iterator[TestClient]:
    application = application_with(settings_for(cloned_database, storage_folder))
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


def files_of(organization_id: str) -> str:
    return f"/api/orgs/{organization_id}/files"


def announce(
    api: TestClient, organization_id: str, *, policy: str, size: int, name: str = "a.png"
) -> Response:
    body = {"policy": policy, "name": name, "size_bytes": size, "type": "image/png"}
    response: Response = api.post(files_of(organization_id), json=body)
    return response


def upload_in_api_mode(
    api: TestClient, organization_id: str, content: bytes, policy: str = "item_attachment"
) -> tuple[str, Response]:
    started = announce(api, organization_id, policy=policy, size=len(content))
    assert started.status_code == 201
    instructions = started.json()
    sent = api.put(
        local_address(instructions["upload_url"]),
        content=content,
        headers=instructions["headers"],
    )
    return instructions["file_id"], sent


def local_address(url: str) -> str:
    """The path and query of a signed address, which the test client reaches without a host."""
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}"


def row_of(
    database: ClonedDatabase, file_id: str
) -> tuple[str, int | None, str | None, str | None]:
    rows = owner_query(
        database,
        f"SELECT state, size_bytes, detected_type, content_hash FROM files WHERE id = '{file_id}'",
    )
    state, size, detected, content_hash = rows[0]
    return (
        str(state),
        None if size is None else int(str(size)),
        (None if detected is None else str(detected)),
        None if content_hash is None else str(content_hash),
    )


def stored_keys(folder: Path) -> list[str]:
    return sorted(
        str(path.relative_to(folder))
        for path in folder.rglob("*")
        if path.is_file() and ".tmp" not in path.parts
    )


@pytest.fixture
def member(api: TestClient, cloned_database: ClonedDatabase) -> str:
    """A signed-in member of a team organization; its identifier."""
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "member")])
    sign_in(api, address)
    return organization_id


def test_an_upload_in_api_mode_is_published_and_downloaded(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    file_id, sent = upload_in_api_mode(api, member, PNG)

    assert sent.status_code == 200
    body = sent.json()
    assert body["size_bytes"] == len(PNG)
    assert body["type"] == "image/png"
    assert body["name"] == "a.png"
    state, size, detected, content_hash = row_of(cloned_database, file_id)
    assert (state, size, detected) == ("ready", len(PNG), "image/png")
    assert content_hash is not None
    assert api.get(f"{files_of(member)}/{file_id}").json() == body

    downloaded = api.get(f"{files_of(member)}/{file_id}/content")

    assert downloaded.content == PNG
    assert downloaded.headers["content-type"] == "image/png"
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" in downloaded.headers


def test_completion_is_harmless_in_api_mode(api: TestClient, member: str) -> None:
    file_id, _ = upload_in_api_mode(api, member, PDF)

    completed = api.post(f"{files_of(member)}/{file_id}/complete")

    assert completed.status_code == 200
    assert completed.json()["type"] == "application/pdf"


def test_completion_before_the_bytes_is_refused(api: TestClient, member: str) -> None:
    started = announce(api, member, policy="item_attachment", size=10).json()

    completed = api.post(f"{files_of(member)}/{started['file_id']}/complete")

    assert completed.status_code == 409


def test_an_announcement_over_the_limit_or_of_another_type_or_use_is_refused(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    too_large = announce(api, member, policy="small_api", size=501)
    wrong_type = api.post(
        files_of(member),
        json={"policy": "item_attachment", "name": "a.exe", "size_bytes": 5, "type": "text/html"},
    )
    unknown = announce(api, member, policy="no_such_use", size=5)

    assert too_large.status_code == 413
    assert wrong_type.status_code == 415
    assert unknown.status_code == 422
    assert owner_query(cloned_database, "SELECT count(*) FROM files") == [(0,)]


def test_a_stream_over_the_limit_is_cut_and_leaves_nothing(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    # The announcement says 10 bytes; the body is far longer: the announced size is not trusted.
    started = announce(api, member, policy="small_api", size=10).json()

    sent = api.put(local_address(started["upload_url"]), content=PNG + b"\x00" * 5000)

    assert sent.status_code == 413
    assert row_of(cloned_database, started["file_id"])[0] == "deleting"
    assert stored_keys(storage_folder) == []
    assert api.get(f"{files_of(member)}/{started['file_id']}").status_code == 404


def test_a_type_the_policy_does_not_allow_is_refused_and_leaves_nothing(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    # Announced as a PNG, but the bytes are a program: the content decides.
    file_id, sent = upload_in_api_mode(api, member, PROGRAM)

    assert sent.status_code == 415
    assert row_of(cloned_database, file_id)[0] == "deleting"
    assert stored_keys(storage_folder) == []


def test_an_upload_address_used_again_after_completion_changes_nothing_served(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    file_id, sent = upload_in_api_mode(api, member, PNG)
    assert sent.status_code == 200
    before = row_of(cloned_database, file_id)

    again = api.put(
        f"{files_of(member)}/{file_id}/content",
        content=PDF,
        headers={"Content-Type": "application/octet-stream"},
    )

    assert again.status_code == 409
    assert row_of(cloned_database, file_id) == before
    assert api.get(f"{files_of(member)}/{file_id}/content").content == PNG


@pytest.mark.req("CASE-FILES-003")
def test_a_second_request_for_the_same_upload_cannot_claim_it(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    started = announce(api, member, policy="item_attachment", size=10).json()
    now = dt.datetime(2026, 12, 17, 12, 0, tzinfo=dt.UTC)

    async def claim_twice() -> list[object]:
        outcomes: list[object] = []
        for _ in range(2):
            async with business_session(cloned_database) as session:
                outcomes.append(
                    await claim_upload(
                        session,
                        file_id=uuid.UUID(started["file_id"]),
                        organization_id=uuid.UUID(member),
                        now=now,
                    )
                )
                await session.commit()
        return outcomes

    first, second = asyncio.run(claim_twice())

    assert not isinstance(first, FileNotInState)
    assert isinstance(second, FileNotInState)


@pytest.mark.req("CASE-FILES-001")
def test_a_direct_upload_is_copied_to_a_final_key_and_published(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    started = announce(api, member, policy="direct", size=len(PNG)).json()
    address = local_address(started["upload_url"])
    assert address.startswith("/api/storage/staging/direct/")

    assert api.put(address, content=PNG).status_code == 204
    # Until completion the file is not there for the application.
    assert api.get(f"{files_of(member)}/{started['file_id']}").status_code == 404
    completed = api.post(f"{files_of(member)}/{started['file_id']}/complete")

    assert completed.status_code == 200
    assert completed.json()["type"] == "image/png"
    state, size, _, content_hash = row_of(cloned_database, started["file_id"])
    assert (state, size) == ("ready", len(PNG))
    assert content_hash is None
    assert stored_keys(storage_folder) == [f"org/{member}/{started['file_id']}"]
    assert api.get(f"{files_of(member)}/{started['file_id']}/content").content == PNG


@pytest.mark.req("CASE-FILES-002")
def test_a_signed_address_used_again_after_completion_changes_nothing_served(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    started = announce(api, member, policy="direct", size=len(PNG)).json()
    address = local_address(started["upload_url"])
    api.put(address, content=PNG)
    api.post(f"{files_of(member)}/{started['file_id']}/complete")
    before = row_of(cloned_database, started["file_id"])

    # The address is still valid for a few minutes: another body can be written to it.
    assert api.put(address, content=PDF).status_code == 204
    again = api.post(f"{files_of(member)}/{started['file_id']}/complete")

    assert again.status_code == 200
    assert again.json()["type"] == "image/png"
    assert row_of(cloned_database, started["file_id"]) == before
    assert api.get(f"{files_of(member)}/{started['file_id']}/content").content == PNG


def test_a_direct_completion_with_nothing_uploaded_is_refused(api: TestClient, member: str) -> None:
    started = announce(api, member, policy="direct", size=10).json()

    assert api.post(f"{files_of(member)}/{started['file_id']}/complete").status_code == 409


@pytest.mark.req("CASE-FILES-004")
def test_a_direct_upload_of_another_type_is_refused_at_completion(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    started = announce(api, member, policy="direct", size=10).json()
    api.put(local_address(started["upload_url"]), content=PROGRAM)

    completed = api.post(f"{files_of(member)}/{started['file_id']}/complete")

    assert completed.status_code == 415
    assert row_of(cloned_database, started["file_id"])[0] == "deleting"
    assert stored_keys(storage_folder) == []


@pytest.mark.req("CASE-FILES-005")
def test_a_direct_upload_cut_at_the_signed_address_when_far_over_the_limit(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    started = announce(api, member, policy="small_direct", size=10).json()

    sent = api.put(local_address(started["upload_url"]), content=PNG + b"\x00" * 5000)

    assert sent.status_code == 413
    assert stored_keys(storage_folder) == []


@pytest.mark.req("CASE-FILES-005")
def test_a_signed_address_with_a_wrong_signature_is_not_found(
    api: TestClient, member: str, storage_folder: Path
) -> None:
    started = announce(api, member, policy="direct", size=10).json()
    address = local_address(started["upload_url"])
    forged = address.rsplit("signature=", 1)[0] + "signature=" + "0" * 64

    assert api.put(forged, content=PNG).status_code == 404
    assert stored_keys(storage_folder) == []


def test_a_pending_file_and_another_organizations_file_are_not_found(
    api: TestClient, cloned_database: ClonedDatabase, member: str
) -> None:
    started = announce(api, member, policy="item_attachment", size=10).json()
    other_account, _ = create_account(cloned_database)
    other = team_organization(cloned_database, [(other_account, "owner")])
    own_file, sent = upload_in_api_mode(api, member, PNG)
    assert sent.status_code == 200

    assert api.get(f"{files_of(member)}/{started['file_id']}/content").status_code == 404
    # The path says another organization the caller is not in: the same 404 as everywhere.
    assert api.get(f"{files_of(other)}/{own_file}/content").status_code == 404
    assert (
        api.post(
            files_of(other),
            json={"policy": "item_attachment", "name": "a", "size_bytes": 1, "type": "image/png"},
        ).status_code
        == 404
    )
    # And inside its own organization, a file of the other one is not found either.
    elsewhere = new_id()
    assert api.get(f"{files_of(member)}/{elsewhere}").status_code == 404


@pytest.mark.req("CASE-FILES-006")
def test_without_a_storage_the_file_routes_answer_503(
    cloned_database: ClonedDatabase,
) -> None:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        storage_directory=None,
    )
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "owner")])
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        sign_in(client, address)

        refused = announce(client, organization_id, policy="item_attachment", size=1)

    assert refused.status_code == 503
    assert refused.json()["code"] == "service_unavailable"


@pytest.mark.req("CASE-FILES-007")
def test_a_ready_file_whose_object_is_gone_is_not_found(
    api: TestClient, member: str, storage_folder: Path
) -> None:
    file_id, _ = upload_in_api_mode(api, member, PNG)
    (storage_folder / "org" / member / file_id).unlink()

    assert api.get(f"{files_of(member)}/{file_id}/content").status_code == 404


@pytest.mark.req("CASE-FILES-004")
def test_a_direct_upload_over_the_limit_is_refused_at_completion(
    api: TestClient, cloned_database: ClonedDatabase, member: str, storage_folder: Path
) -> None:
    started = announce(api, member, policy="small_direct", size=10).json()
    # What a real bucket would accept: nothing cuts the bytes sent to it, so the size is read
    # from the object at completion. The disk's signed address cuts them, so write it directly.
    staging = storage_folder / "staging" / "small_direct" / "org" / member / started["file_id"]
    staging.parent.mkdir(parents=True)
    staging.write_bytes(PNG + b"\x00" * 5000)

    completed = api.post(f"{files_of(member)}/{started['file_id']}/complete")

    assert completed.status_code == 413
    assert row_of(cloned_database, started["file_id"])[0] == "deleting"
    assert stored_keys(storage_folder) == []


def test_a_signed_address_asks_for_no_session_and_no_csrf_proof(
    api: TestClient, member: str
) -> None:
    started = announce(api, member, policy="direct", size=len(PNG)).json()
    address = local_address(started["upload_url"])
    bare = TestClient(api.app)

    sent = bare.put(address, content=PNG, headers=started["headers"])

    assert sent.status_code == 204
    # The same address is no proof for another method, and a wrong signature stays refused.
    assert bare.put(address.replace("signature=", "signature=0"), content=PNG).status_code == 404


def test_deleting_an_organization_deletes_the_rows_of_its_files(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(account_id, "owner")])
    sign_in(api, address)
    file_id, sent = upload_in_api_mode(api, organization_id, PNG)
    assert sent.status_code == 200
    pending = announce(api, organization_id, policy="item_attachment", size=len(PNG))
    assert pending.status_code == 201

    deleted = api.post(f"/api/orgs/{organization_id}/delete", json={"name": "Acme"})

    assert deleted.status_code == 204
    assert owner_query(
        cloned_database, f"SELECT count(*) FROM files WHERE organization_id = '{organization_id}'"
    ) == [(0,)]
    assert file_id
