"""Each sensitive action of the organizations writes its audit event, in its own transaction.

The routes run against a copy of the migrated database, with the real roles; what is read back is
read as the owner role (ADR-0077, point 4). An event is present when the action happened, absent
when it was refused, and rolled back with the action when writing it fails.
"""

import re
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import SecretStr

from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
ORGANIZATIONS = "/api/orgs"
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
LINK = re.compile(r"/invite#token=([A-Za-z0-9_-]{43})")
COLUMNS = (
    "action, actor_type, actor_id::text, organization_id::text, target_type, target_id::text,"
    " details, request_id"
)


def new_id() -> str:
    return str(uuid.uuid4())  # noqa: TID251 - a test's own identifier


def create_account(database: ClonedDatabase) -> tuple[str, str]:
    """An active account that signs in with the passphrase: its identifier and address."""
    account_id, method_id, address = new_id(), new_id(), f"person-{new_id()}@example.org"
    owner_query(
        database,
        "INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', 'active', '{address}', now())",
    )
    owner_query(
        database,
        "INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
        f" ('{method_id}', '{account_id}', 'local', '{account_id}')",
    )
    owner_query(
        database,
        "INSERT INTO credentials (sign_in_method_id, password_hash) VALUES"  # noqa: S608
        f" ('{method_id}', '{hash_password(CHEAP, PASSPHRASE)}')",
    )
    return account_id, address


def team_organization(database: ClonedDatabase, members: list[tuple[str, str]]) -> str:
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"  # noqa: S608
        f" ('{organization_id}', false, 'Acme')",
    )
    for account_id, role in members:
        owner_query(
            database,
            "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"  # noqa: S608
            f" ('{new_id()}', '{organization_id}', '{account_id}', '{role}')",
        )
    return organization_id


def build_api(database: ClonedDatabase) -> TestClient:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        public_url="https://app.example.org",
        enabled_locales=("en", "fr"),
    )
    return TestClient(create_app(settings), headers=CSRF_PROOF)


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database) as client:
        yield client


def sign_in(client: TestClient, address: str) -> None:
    body = {"email": address, "password": PASSPHRASE}
    assert client.post("/api/auth/sign-in", json=body).status_code == 200


def events(database: ClonedDatabase) -> list[tuple[Any, ...]]:
    return owner_query(
        database,
        f"SELECT {COLUMNS} FROM audit_events ORDER BY occurred_at, id",  # noqa: S608
    )


def tokens_in_outbox(database: ClonedDatabase) -> list[str]:
    rows = owner_query(
        database, "SELECT text_body FROM email_outbox WHERE status = 'queued' ORDER BY created_at"
    )
    return [match.group(1) for (body,) in rows if (match := LINK.search(str(body)))]


def test_creating_an_organization_records_who_created_what(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    sign_in(api, address)

    response = api.post(ORGANIZATIONS, json={"name": "Acme"})

    organization_id = response.json()["id"]
    assert events(cloned_database) == [
        (
            "organization.created",
            "account",
            account_id,
            organization_id,
            "organization",
            organization_id,
            {},
            response.headers["x-request-id"],
        )
    ]
    # The time of the event is the application's, the recording time the database's.
    assert owner_query(
        cloned_database,
        "SELECT recorded_at >= occurred_at - interval '1 minute' FROM audit_events",
    ) == [(True,)]


def test_a_refused_creation_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    _, address = create_account(cloned_database)
    sign_in(api, address)

    assert api.post(ORGANIZATIONS, json={"name": ""}).status_code == 422

    assert events(cloned_database) == []


def test_a_rename_records_the_rename_and_a_refused_one_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    sign_in(api, address)
    organization_id = api.post(ORGANIZATIONS, json={"name": "Acme"}).json()["id"]
    path = f"{ORGANIZATIONS}/{organization_id}"

    stale = api.patch(path, json={"name": "Other"}, headers={"If-Match": '"7"'})
    unchanged = api.patch(path, json={}, headers={"If-Match": '"1"'})
    renamed = api.patch(path, json={"name": "Globex"}, headers={"If-Match": '"1"'})

    assert (stale.status_code, unchanged.status_code, renamed.status_code) == (412, 200, 200)
    assert [row[:6] for row in events(cloned_database)[1:]] == [
        (
            "organization.renamed",
            "account",
            account_id,
            organization_id,
            "organization",
            organization_id,
        )
    ]


def test_a_role_change_records_both_roles_and_asking_for_the_role_held_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    member_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )
    sign_in(api, address)
    path = f"{ORGANIZATIONS}/{organization_id}/members/{member_id}"

    assert api.patch(path, json={"role": "member"}).status_code == 200
    assert events(cloned_database) == []
    assert api.patch(path, json={"role": "admin"}).status_code == 200

    ((action, actor_type, actor_id, org, target_type, target_id, details, _),) = events(
        cloned_database
    )
    assert (action, actor_type, actor_id, org) == (
        "membership.role_changed",
        "account",
        owner_id,
        organization_id,
    )
    assert (target_type, target_id) == ("account", member_id)
    assert details == {"previous_role": "member", "role": "admin"}


def test_a_refused_role_change_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, address)

    refused = api.patch(
        f"{ORGANIZATIONS}/{organization_id}/members/{owner_id}", json={"role": "member"}
    )

    assert refused.status_code == 409
    assert events(cloned_database) == []


def test_removing_a_member_and_leaving_are_two_different_events(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    removed_id, _ = create_account(cloned_database)
    leaver_id, leaver_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (removed_id, "admin"), (leaver_id, "member")]
    )
    sign_in(api, address)

    assert api.delete(f"{ORGANIZATIONS}/{organization_id}/members/{removed_id}").status_code == 204
    api.cookies.clear()
    sign_in(api, leaver_address)
    assert api.post(f"{ORGANIZATIONS}/{organization_id}/leave").status_code == 204

    assert [row[:7] for row in events(cloned_database)] == [
        (
            "membership.removed",
            "account",
            owner_id,
            organization_id,
            "account",
            removed_id,
            {"role": "admin"},
        ),
        (
            "membership.left",
            "account",
            leaver_id,
            organization_id,
            "account",
            leaver_id,
            {"role": "member"},
        ),
    ]


def test_a_refused_departure_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    member_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (member_id, "member")]
    )
    sign_in(api, address)

    assert api.post(f"{ORGANIZATIONS}/{organization_id}/leave").status_code == 409

    assert events(cloned_database) == []


def test_deleting_an_organization_records_an_event_that_outlives_it(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, address)

    deleted = api.post(f"{ORGANIZATIONS}/{organization_id}/delete", json={"name": "Acme"})

    assert deleted.status_code == 204
    assert owner_query(cloned_database, "SELECT count(*) FROM organizations") == [(0,)]
    assert [row[:6] for row in events(cloned_database)] == [
        (
            "organization.deleted",
            "account",
            owner_id,
            organization_id,
            "organization",
            organization_id,
        )
    ]


def test_a_refused_deletion_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, address)

    wrong_name = api.post(f"{ORGANIZATIONS}/{organization_id}/delete", json={"name": "Nope"})

    assert wrong_name.status_code == 422
    assert events(cloned_database) == []


def test_an_invitation_and_its_acceptance_are_recorded_without_the_address(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    guest_id, guest_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, owner_address)

    sent = api.post(
        f"{ORGANIZATIONS}/{organization_id}/invitations",
        json={"email": guest_address, "role": "admin"},
    )
    invitation_id = sent.json()["id"]
    api.cookies.clear()
    sign_in(api, guest_address)
    (token,) = tokens_in_outbox(cloned_database)
    accepted = api.post("/api/invitations/accept", json={"token": token})

    assert (sent.status_code, accepted.status_code) == (201, 200)
    assert [row[:7] for row in events(cloned_database)] == [
        (
            "membership.invited",
            "account",
            owner_id,
            organization_id,
            "invitation",
            invitation_id,
            {"role": "admin"},
        ),
        (
            "membership.invitation_accepted",
            "account",
            guest_id,
            organization_id,
            "invitation",
            invitation_id,
            {"role": "admin"},
        ),
    ]
    # Personal data is referenced by identifier, never copied (ADR-0077, point 5).
    assert owner_query(
        cloned_database,
        f"SELECT count(*) FROM audit_events WHERE audit_events::text LIKE '%{guest_address}%'"  # noqa: S608
        f" OR audit_events::text LIKE '%{token}%'",
    ) == [(0,)]


def test_a_refused_invitation_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, owner_address)
    body = {"email": "guest@example.org", "role": "member"}
    path = f"{ORGANIZATIONS}/{organization_id}/invitations"
    assert api.post(path, json=body).status_code == 201

    assert api.post(path, json=body).status_code == 409

    assert len(events(cloned_database)) == 1


class EventNotWrittenError(Exception):
    """The failure a test injects where the event is written."""


async def failing_record(*_arguments: object) -> None:
    raise EventNotWrittenError


# Each action, as a call of the signed-in owner: (organization, member, other owner) are known.
ACTIONS = {
    "created": lambda api, org, member, other: api.post(ORGANIZATIONS, json={"name": "New"}),
    "renamed": lambda api, org, member, other: api.patch(
        f"{ORGANIZATIONS}/{org}", json={"name": "Globex"}, headers={"If-Match": '"1"'}
    ),
    "deleted": lambda api, org, member, other: api.post(
        f"{ORGANIZATIONS}/{org}/delete", json={"name": "Acme"}
    ),
    "role_changed": lambda api, org, member, other: api.patch(
        f"{ORGANIZATIONS}/{org}/members/{member}", json={"role": "admin"}
    ),
    "removed": lambda api, org, member, other: api.delete(
        f"{ORGANIZATIONS}/{org}/members/{member}"
    ),
    "left": lambda api, org, member, other: api.post(f"{ORGANIZATIONS}/{org}/leave"),
    "invited": lambda api, org, member, other: api.post(
        f"{ORGANIZATIONS}/{org}/invitations", json={"email": "new@example.org", "role": "member"}
    ),
}


def business_rows(database: ClonedDatabase) -> list[list[tuple[Any, ...]]]:
    return [
        owner_query(database, f"SELECT * FROM {table} ORDER BY id")  # noqa: S608
        for table in ("organizations", "memberships", "invitations", "email_outbox")
    ]


@pytest.mark.parametrize("action", list(ACTIONS))
def test_an_event_that_cannot_be_written_rolls_the_action_back(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    owner_id, address = create_account(cloned_database)
    other_id, _ = create_account(cloned_database)
    member_id, _ = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (other_id, "owner"), (member_id, "member")]
    )
    before = business_rows(cloned_database)
    monkeypatch.setattr("app.platform.organizations.routes.record_event", failing_record)
    monkeypatch.setattr("app.platform.organizations.invitation_routes.record_event", failing_record)
    with build_api(cloned_database) as api:
        sign_in(api, address)

        with pytest.raises(EventNotWrittenError):
            ACTIONS[action](api, organization_id, member_id, other_id)

    assert business_rows(cloned_database) == before
    assert events(cloned_database) == []


def test_an_acceptance_whose_event_cannot_be_written_leaves_the_invitation_open(
    api: TestClient, cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    _, guest_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, owner_address)
    body = {"email": guest_address, "role": "member"}
    assert api.post(f"{ORGANIZATIONS}/{organization_id}/invitations", json=body).status_code == 201
    api.cookies.clear()
    sign_in(api, guest_address)
    (token,) = tokens_in_outbox(cloned_database)
    before = business_rows(cloned_database)
    monkeypatch.setattr("app.platform.organizations.invitation_routes.record_event", failing_record)

    with pytest.raises(EventNotWrittenError):
        api.post("/api/invitations/accept", json={"token": token})

    assert business_rows(cloned_database) == before
    assert [row[0] for row in events(cloned_database)] == ["membership.invited"]


def test_a_request_without_a_session_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    response: httpx.Response = api.post(ORGANIZATIONS, json={"name": "Acme"})

    assert response.status_code == 401
    assert events(cloned_database) == []


def invite_as_owner(
    api: TestClient, database: ClonedDatabase, role: str = "admin"
) -> tuple[str, str, str, str]:
    """An owner signed in who invited an address: (organization, owner, invitation, address)."""
    owner_id, owner_address = create_account(database)
    organization_id = team_organization(database, [(owner_id, "owner")])
    sign_in(api, owner_address)
    address = f"guest-{new_id()}@example.org"
    sent = api.post(
        f"{ORGANIZATIONS}/{organization_id}/invitations", json={"email": address, "role": role}
    )
    assert sent.status_code == 201
    return organization_id, owner_id, sent.json()["id"], address


@pytest.mark.req("CASE-ORG-042")
def test_sending_again_and_revoking_an_invitation_are_recorded_without_the_address(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, owner_id, invitation_id, address = invite_as_owner(api, cloned_database)
    path = f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}"

    resent = api.post(f"{path}/resend")
    revoked = api.delete(path)

    assert (resent.status_code, revoked.status_code) == (200, 204)
    assert [row[:7] for row in events(cloned_database)[1:]] == [
        (
            code,
            "account",
            owner_id,
            organization_id,
            "invitation",
            invitation_id,
            {"role": "admin"},
        )
        for code in ("membership.invitation_resent", "membership.invitation_revoked")
    ]
    assert owner_query(
        cloned_database,
        f"SELECT count(*) FROM audit_events WHERE audit_events::text LIKE '%{address}%'",  # noqa: S608
    ) == [(0,)]


@pytest.mark.req("CASE-ORG-042")
def test_the_owner_reads_both_events_on_the_activity_page(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, invitation_id, _address = invite_as_owner(api, cloned_database)
    path = f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}"
    assert api.post(f"{path}/resend").status_code == 200
    assert api.delete(path).status_code == 204

    activity = api.get(f"{ORGANIZATIONS}/{organization_id}/activity").json()

    assert [item["action"] for item in activity["items"]] == [
        "membership.invitation_revoked",
        "membership.invitation_resent",
        "membership.invited",
    ]
    assert activity["items"][0]["details"] == {"role": "admin"}


@pytest.mark.req("CASE-ORG-042")
def test_a_refused_resend_or_revoke_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, invitation_id, _address = invite_as_owner(api, cloned_database)
    path = f"{ORGANIZATIONS}/{organization_id}/invitations"
    assert api.delete(f"{path}/{invitation_id}").status_code == 204
    recorded = len(events(cloned_database))

    again = api.delete(f"{path}/{invitation_id}")
    resent = api.post(f"{path}/{invitation_id}/resend")
    unknown = api.delete(f"{path}/{new_id()}")

    assert (again.status_code, resent.status_code, unknown.status_code) == (404, 404, 404)
    assert len(events(cloned_database)) == recorded


@pytest.mark.req("CASE-ORG-042")
def test_a_resend_or_revoke_refused_for_the_role_records_nothing(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, invitation_id, _address = invite_as_owner(
        api, cloned_database, "owner"
    )
    admin_id, admin_address = create_account(cloned_database)
    owner_query(
        cloned_database,
        "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization_id}', '{admin_id}', 'admin')",
    )
    recorded = events(cloned_database)
    path = f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}"

    with build_api(cloned_database) as admin:
        sign_in(admin, admin_address)
        statuses = [admin.post(f"{path}/resend").status_code, admin.delete(path).status_code]

    assert statuses == [403, 403]
    assert events(cloned_database) == recorded


@pytest.mark.req("CASE-ORG-042")
@pytest.mark.parametrize("action", ["resend", "revoke"])
def test_an_invitation_whose_event_cannot_be_written_stays_as_it_was(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    with build_api(cloned_database) as api:
        organization_id, _owner, invitation_id, _address = invite_as_owner(api, cloned_database)
        before = business_rows(cloned_database)
        recorded = events(cloned_database)
        monkeypatch.setattr(
            "app.platform.organizations.invitation_routes.record_event", failing_record
        )
        path = f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}"

        with pytest.raises(EventNotWrittenError):
            if action == "resend":
                api.post(f"{path}/resend")
            else:
                api.delete(path)

    assert business_rows(cloned_database) == before
    assert events(cloned_database) == recorded
