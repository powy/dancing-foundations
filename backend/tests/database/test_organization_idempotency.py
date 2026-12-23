"""Keys, the limit per account and the last member leaving, on a real database (C11, ADR-0068).

Each test works on its own copy of the migrated database, with the real roles. What a client sees
of a replay or of the limit from outside is in `conformance/organizations/`; these need joined
organizations, a member removed in between, a small limit, requests that overlap and the tables.
"""

import asyncio
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import sqlalchemy as sa
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from test_invitations import (
    add_membership,
    build_api,
    create_account,
    new_id,
    personal_organization,
    team_organization,
)
from test_organizations import ORGANIZATIONS, leave, remove, sign_in

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

KEY = "Idempotency-Key"
LIMIT = 2


def new_key() -> str:
    return new_id()


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    rows = owner_query(database, f"SELECT count(*) FROM {table} WHERE {where}")  # noqa: S608
    return int(str(rows[0][0]))


def create(client: TestClient, name: str, key: str | None = None) -> httpx.Response:
    headers = {} if key is None else {KEY: key}
    response: httpx.Response = client.post(ORGANIZATIONS, json={"name": name}, headers=headers)
    return response


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database, max_organizations_per_account=LIMIT) as client:
        yield client


def signed_in_account(api: TestClient, database: ClonedDatabase) -> str:
    account_id, address = create_account(database)
    personal_organization(database, account_id)
    sign_in(api, address)
    return account_id


@pytest.mark.req("CONF-ORG-016")
def test_a_creation_sent_again_with_its_key_creates_once(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in_account(api, cloned_database)
    key = new_key()

    first = create(api, "Acme", key)
    again = create(api, "Acme", key)

    assert first.status_code == again.status_code == 201
    assert again.json() == first.json()
    for name in ("location", "etag", "cache-control"):
        assert again.headers[name] == first.headers[name]
    assert count(cloned_database, "organizations", "NOT is_personal") == 1
    assert count(cloned_database, "audit_events", "action = 'organization.created'") == 1
    assert count(cloned_database, "idempotency_keys", "state = 'complete'") == 1


@pytest.mark.req("CONF-ORG-016")
def test_the_key_of_another_name_or_another_account_is_never_an_answer_for_it(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in_account(api, cloned_database)
    key = new_key()
    first = create(api, "Acme", key)

    other_name = create(api, "Beta", key)

    assert other_name.status_code == 422
    assert other_name.json()["code"] == "idempotency_key_reused"
    assert first.json()["id"] not in other_name.text
    # Another account that sends the same key makes its own request.
    api.cookies.clear()
    signed_in_account(api, cloned_database)
    second = create(api, "Acme", key)
    assert second.status_code == 201
    assert second.json()["id"] != first.json()["id"]


@pytest.mark.req("CASE-ORG-043")
def test_the_limit_counts_made_and_joined_teams_never_the_personal_one(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in_account(api, cloned_database)
    other_id, _ = create_account(cloned_database)
    joined = team_organization(cloned_database, [(other_id, "owner")])
    add_membership(cloned_database, joined, account_id, "member")

    made = create(api, "Mine")
    beyond = create(api, "One too many")

    assert made.status_code == 201
    assert (beyond.status_code, beyond.json()["code"]) == (409, "organization_limit_reached")
    assert count(cloned_database, "organizations", "NOT is_personal") == 2
    # Leaving the joined one frees a place.
    assert leave(api, joined).status_code == 204
    assert create(api, "Again").status_code == 201


@pytest.mark.req("CASE-ORG-043")
def test_a_refusal_at_the_limit_keeps_no_key_and_a_replay_still_answers(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in_account(api, cloned_database)
    first_key, refused_key = new_key(), new_key()
    first = create(api, "One", first_key)
    assert create(api, "Two").status_code == 201

    refused = create(api, "Three", refused_key)
    replay = create(api, "One", first_key)

    assert refused.status_code == 409
    assert count(cloned_database, "idempotency_keys") == 1
    assert (replay.status_code, replay.json()) == (201, first.json())
    # The refused key was never kept: once a place is free it creates.
    assert leave(api, first.json()["id"], "One").status_code == 204
    assert create(api, "Three", refused_key).status_code == 201


@pytest.mark.req("CASE-ORG-043")
def test_two_creations_at_once_one_place_short_of_the_limit_create_one(
    cloned_database: ClonedDatabase,
) -> None:
    with build_api(cloned_database, max_organizations_per_account=1) as client:
        signed_in_account(client, cloned_database)
        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(lambda name: create(client, name), ["Acme", "Beta"]))

    assert sorted(answer.status_code for answer in answers) == [201, 409]
    assert count(cloned_database, "organizations", "NOT is_personal") == 1


@pytest.mark.req("CASE-ORG-044")
def test_the_last_member_leaving_deletes_the_organization_and_records_it(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in_account(api, cloned_database)
    made = create(api, "Acme").json()["id"]
    kept = create(api, "Kept").json()["id"]
    owner_query(
        cloned_database,
        "INSERT INTO invitations (id, organization_id, email, role, token_hash, invited_by,"  # noqa: S608
        " language, expires_at) VALUES"
        f" ('{new_id()}', '{made}', 'invited@example.org', 'member',"
        f" sha256(convert_to(gen_random_uuid()::text, 'UTF8')), '{account_id}', 'en',"
        " now() + interval '7 days')",
    )

    unconfirmed = leave(api, made)
    wrong_name = leave(api, made, "Other")
    assert (unconfirmed.status_code, wrong_name.status_code) == (422, 422)
    assert unconfirmed.json()["errors"][0]["location"] == ["body", "name"]
    assert count(cloned_database, "organizations", f"id = '{made}'") == 1

    left = leave(api, made, "Acme")

    assert left.status_code == 204
    assert left.headers["cache-control"] == "private, no-store"
    assert count(cloned_database, "organizations", f"id = '{made}'") == 0
    assert count(cloned_database, "memberships", f"organization_id = '{made}'") == 0
    assert count(cloned_database, "invitations", f"organization_id = '{made}'") == 0
    assert count(cloned_database, "organizations", f"id = '{kept}'") == 1
    assert api.get(f"{ORGANIZATIONS}/{made}").status_code == 404
    actions = owner_query(
        cloned_database,
        "SELECT action, actor_id::text FROM audit_events"  # noqa: S608
        f" WHERE organization_id = '{made}' AND action IN"
        " ('membership.left', 'organization.deleted') ORDER BY action",
    )
    assert actions == [("membership.left", account_id), ("organization.deleted", account_id)]


@pytest.mark.req("CASE-ORG-044")
def test_the_last_owner_with_other_members_still_cannot_leave_and_a_personal_one_is_kept(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id = signed_in_account(api, cloned_database)
    other_id, _ = create_account(cloned_database)
    shared = team_organization(cloned_database, [(account_id, "owner"), (other_id, "member")])
    personal = owner_query(
        cloned_database,
        f"SELECT id::text FROM organizations WHERE personal_account_id = '{account_id}'",  # noqa: S608
    )[0][0]

    assert leave(api, shared).status_code == 409
    assert leave(api, str(personal)).status_code == 409
    assert count(cloned_database, "organizations", f"id IN ('{shared}', '{personal}')") == 2


def invite(
    client: TestClient, organization_id: str, address: str, key: str | None = None
) -> httpx.Response:
    headers = {} if key is None else {KEY: key}
    response: httpx.Response = client.post(
        f"{ORGANIZATIONS}/{organization_id}/invitations",
        json={"email": address, "role": "member"},
        headers=headers,
    )
    return response


def owner_with_organization(api: TestClient, database: ClonedDatabase) -> tuple[str, str, str, str]:
    """An owner signed in, a second member, the organization, and the owner's address."""
    owner_id, address = create_account(database)
    member_id, _ = create_account(database)
    organization_id = team_organization(database, [(owner_id, "owner"), (member_id, "admin")])
    sign_in(api, address)
    return owner_id, member_id, organization_id, address


@pytest.mark.req("CASE-ORG-045")
def test_an_invitation_sent_again_with_its_key_writes_one_invitation_email_and_event(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    _, _, organization_id, _ = owner_with_organization(api, cloned_database)
    key = new_key()

    first = invite(api, organization_id, "guest@example.org", key)
    again = invite(api, organization_id, "guest@example.org", key)
    other_address = invite(api, organization_id, "other@example.org", key)

    assert first.status_code == again.status_code == 201
    assert again.json() == first.json()
    assert (other_address.status_code, other_address.json()["code"]) == (
        422,
        "idempotency_key_reused",
    )
    assert first.json()["id"] not in other_address.text
    assert count(cloned_database, "invitations") == 1
    assert count(cloned_database, "email_outbox") == 1
    assert count(cloned_database, "audit_events", "action = 'membership.invited'") == 1


@pytest.mark.req("CASE-ORG-045")
def test_a_refused_invitation_leaves_no_key_and_a_removed_member_cannot_replay(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    _, member_id, organization_id, owner_address = owner_with_organization(api, cloned_database)
    assert invite(api, organization_id, "guest@example.org").status_code == 201
    key = new_key()

    refused = invite(api, organization_id, "guest@example.org", key)

    assert refused.status_code == 409
    assert count(cloned_database, "idempotency_keys") == 0
    # The same key serves for another address, since the refusal kept nothing.
    accepted = invite(api, organization_id, "next@example.org", key)
    assert accepted.status_code == 201
    # Removed since, the admin who sent it cannot replay the answer.
    api.cookies.clear()
    admin_address = str(
        owner_query(cloned_database, f"SELECT email FROM accounts WHERE id = '{member_id}'")[0][0]  # noqa: S608
    )
    sign_in(api, admin_address)
    admin_key = new_key()
    assert invite(api, organization_id, "third@example.org", admin_key).status_code == 201
    api.cookies.clear()
    sign_in(api, owner_address)
    assert remove(api, organization_id, member_id).status_code == 204
    api.cookies.clear()
    sign_in(api, admin_address)
    replay = invite(api, organization_id, "third@example.org", admin_key)
    assert replay.status_code == 404


@pytest.mark.req("CASE-ORG-045")
def test_sending_again_with_its_key_mails_once_and_the_key_is_for_that_invitation(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    _, _, organization_id, _ = owner_with_organization(api, cloned_database)
    one = invite(api, organization_id, "one@example.org").json()["id"]
    two = invite(api, organization_id, "two@example.org").json()["id"]
    key = new_key()

    def resend(invitation_id: str, sent_key: str) -> httpx.Response:
        response: httpx.Response = api.post(
            f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}/resend",
            headers={KEY: sent_key},
        )
        return response

    first = resend(one, key)
    again = resend(one, key)
    other = resend(two, key)

    assert first.status_code == again.status_code == 200
    assert again.json() == first.json()
    assert (other.status_code, other.json()["code"]) == (422, "idempotency_key_reused")
    # Two invitations and one sending again: three emails, not four.
    assert count(cloned_database, "email_outbox") == 3
    assert count(cloned_database, "audit_events", "action = 'membership.invitation_resent'") == 1


@pytest.mark.req("CASE-ORG-043")
def test_a_creation_waits_for_the_lock_of_the_personal_organization(
    cloned_database: ClonedDatabase,
) -> None:
    async def scenario(client: TestClient, account_id: str) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            await session.execute(
                sa.text("SELECT id FROM organizations WHERE personal_account_id = :id FOR UPDATE"),
                {"id": uuid.UUID(account_id)},
            )
            request = asyncio.create_task(asyncio.to_thread(create, client, "Acme"))
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, (await request).status_code

    with build_api(cloned_database, max_organizations_per_account=LIMIT) as client:
        account_id = signed_in_account(client, cloned_database)
        waited, status = asyncio.run(scenario(client, account_id))

    assert waited
    assert status == 201


@pytest.mark.req("CASE-ORG-045")
def test_a_member_demoted_since_the_first_request_cannot_replay_an_invitation(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    _, member_id, organization_id, owner_address = owner_with_organization(api, cloned_database)
    admin_address = str(
        owner_query(cloned_database, f"SELECT email FROM accounts WHERE id = '{member_id}'")[0][0]  # noqa: S608
    )
    api.cookies.clear()
    sign_in(api, admin_address)
    key = new_key()
    first = invite(api, organization_id, "guest@example.org", key)
    assert first.status_code == 201
    owner_query(
        cloned_database,
        f"UPDATE memberships SET role = 'member' WHERE account_id = '{member_id}'",  # noqa: S608
    )

    replay = invite(api, organization_id, "guest@example.org", key)

    assert replay.status_code == 403
    assert first.json()["id"] not in replay.text


@pytest.mark.req("CASE-ORG-044")
def test_the_last_member_leaving_needs_a_recent_proof_of_identity(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    signed_in_account(api, cloned_database)
    made = create(api, "Acme").json()["id"]
    owner_query(
        cloned_database, "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'"
    )

    stale = leave(api, made, "Acme")

    assert (stale.status_code, stale.json()["code"]) == (403, "reauthentication_required")
    assert count(cloned_database, "organizations", f"id = '{made}'") == 1
