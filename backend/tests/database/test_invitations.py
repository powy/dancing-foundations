"""Invitations to an organization on a real database (C11, ADR-0044, ADR-0045, ADR-0085).

Each test works on its own copy of the migrated database and drives the application's routes with
test clients that run the application's start-up. What is read back is read as the owner role. The
link of an invitation is read from the outbox, where its email waits for a worker.
"""

import asyncio
import re
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import sqlalchemy as sa
from csrf_proof import CSRF_PROOF
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordHashParameters, hash_password
from pydantic import SecretStr

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.operator import OperatorContext
from app.platform.accounts.api import Done, block_account
from app.platform.organizations.service import lock_organization

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
SIGN_IN = "/api/auth/sign-in"
ORGANIZATIONS = "/api/orgs"
PUBLIC_URL = "https://app.example.org"
CHEAP = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
LINK = re.compile(r"/invite#token=([A-Za-z0-9_-]{43})")


def new_id() -> str:
    return str(uuid.uuid4())  # noqa: TID251 - a test's own identifier


def create_account(database: ClonedDatabase, address: str | None = None) -> tuple[str, str]:
    """An active account that signs in with the passphrase: its identifier and address."""
    account_id, method_id = new_id(), new_id()
    address = address or f"person-{new_id()}@example.org"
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


def add_membership(
    database: ClonedDatabase, organization_id: str, account_id: str, role: str
) -> None:
    owner_query(
        database,
        "INSERT INTO memberships (id, organization_id, account_id, role) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization_id}', '{account_id}', '{role}')",
    )


def team_organization(database: ClonedDatabase, members: list[tuple[str, str]]) -> str:
    """A team organization holding these (account, role) memberships; its identifier."""
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, name) VALUES"  # noqa: S608
        f" ('{organization_id}', false, 'Acme')",
    )
    for account_id, role in members:
        add_membership(database, organization_id, account_id, role)
    return organization_id


def personal_organization(database: ClonedDatabase, account_id: str) -> str:
    organization_id = new_id()
    owner_query(
        database,
        "INSERT INTO organizations (id, is_personal, personal_account_id) VALUES"  # noqa: S608
        f" ('{organization_id}', true, '{account_id}')",
    )
    add_membership(database, organization_id, account_id, "owner")
    return organization_id


def settings_for(database: ClonedDatabase, **changes: object) -> Settings:
    values: dict[str, object] = {
        "environment": Environment.TEST,
        "database_url": SecretStr(database.application_url),
        "argon2_memory_kib": 64,
        "argon2_time_cost": 1,
        "session_cookie_name": "session",
        "session_cookie_secure": False,
        "public_url": PUBLIC_URL,
        "enabled_locales": ("en", "fr"),
        **changes,
    }
    return Settings(**values)  # type: ignore[arg-type]


def build_api(database: ClonedDatabase, **changes: object) -> TestClient:
    from app.main import create_app  # noqa: PLC0415 - after the settings are known

    return TestClient(create_app(settings_for(database, **changes)), headers=CSRF_PROOF)


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    with build_api(cloned_database) as client:
        yield client


def sign_in(client: TestClient, address: str) -> None:
    assert client.post(SIGN_IN, json={"email": address, "password": PASSPHRASE}).status_code == 200


def invite(
    client: TestClient, organization_id: str, address: str, role: str = "member", **more: object
) -> httpx.Response:
    response: httpx.Response = client.post(
        f"{ORGANIZATIONS}/{organization_id}/invitations",
        json={"email": address, "role": role, **more},
    )
    return response


def tokens_in_outbox(database: ClonedDatabase) -> list[str]:
    """The token of each queued invitation email, oldest first."""
    rows = owner_query(
        database, "SELECT text_body FROM email_outbox WHERE status = 'queued' ORDER BY created_at"
    )
    return [match.group(1) for (body,) in rows if (match := LINK.search(str(body)))]


def lookup(client: TestClient, token: str) -> httpx.Response:
    response: httpx.Response = client.post("/api/invitations/lookup", json={"token": token})
    return response


def accept(client: TestClient, token: str) -> httpx.Response:
    response: httpx.Response = client.post("/api/invitations/accept", json={"token": token})
    return response


def roles_of(database: ClonedDatabase, organization_id: str) -> dict[str, str]:
    rows = owner_query(
        database,
        f"SELECT account_id, role FROM memberships WHERE organization_id = '{organization_id}'",  # noqa: S608
    )
    return {str(account): str(role) for account, role in rows}


def invitation_rows(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT id, email, role, accepted_at IS NOT NULL, revoked_at IS NOT NULL, invited_by"
        " FROM invitations ORDER BY created_at",
    )


def owner_with_pending_invitation(
    api: TestClient, database: ClonedDatabase, role: str = "member"
) -> tuple[str, str, str, str]:
    """An organization, its owner signed in, an invited address: (organization, owner, address, token)."""
    owner_id, owner_address = create_account(database)
    organization_id = team_organization(database, [(owner_id, "owner")])
    sign_in(api, owner_address)
    address = f"guest-{new_id()}@example.org"
    assert invite(api, organization_id, address, role).status_code == 201
    return organization_id, owner_id, address, tokens_in_outbox(database)[-1]


@pytest.mark.req("CASE-ORG-014")
def test_an_owner_invites_an_address_and_the_email_waits_in_the_outbox(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    sign_in(api, owner_address)

    response = invite(api, organization_id, "  Guest@Example.ORG ", "admin", language="fr")

    assert response.status_code == 201
    body = response.json()
    assert (body["email"], body["role"]) == ("guest@example.org", "admin")
    assert set(body) == {"id", "email", "role", "created_at", "expires_at"}
    assert body["expires_at"].endswith("Z")
    assert response.headers["cache-control"] == "private, no-store"
    ((recipient, subject, text, html),) = owner_query(
        cloned_database,
        "SELECT recipient, subject, text_body, html_body FROM email_outbox WHERE status = 'queued'",
    )
    (token,) = tokens_in_outbox(cloned_database)
    assert recipient == "guest@example.org"
    assert f"{PUBLIC_URL}/invite#token={token}" in str(text)
    assert token in str(html)
    # In French, since it was asked for; the organization's name is in the body, not the subject.
    assert "invité" in str(subject)
    assert "Acme" in str(text)
    assert "Acme" not in str(subject)
    # Only the hash of the token is stored.
    ((stored_hash, hash_length),) = owner_query(
        cloned_database, "SELECT token_hash, length(token_hash) FROM invitations"
    )
    assert token not in str(stored_hash)
    assert hash_length == 32


@pytest.mark.req("CASE-ORG-015")
@pytest.mark.parametrize(
    ("caller", "role", "status"),
    [
        ("owner", "owner", 201),
        ("owner", "member", 201),
        ("admin", "member", 201),
        ("admin", "admin", 201),
        ("admin", "owner", 403),
        ("member", "member", 403),
    ],
)
def test_the_right_to_invite_follows_the_role_of_the_caller_and_the_role_offered(
    api: TestClient, cloned_database: ClonedDatabase, caller: str, role: str, status: int
) -> None:
    owner_id, _ = create_account(cloned_database)
    caller_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner"), (caller_id, caller)])
    sign_in(api, address)

    response = invite(api, organization_id, "guest@example.org", role)

    assert response.status_code == status
    assert len(invitation_rows(cloned_database)) == (1 if status == 201 else 0)
    assert len(tokens_in_outbox(cloned_database)) == (1 if status == 201 else 0)
    if status == 403:
        assert response.json()["code"] == "forbidden"


@pytest.mark.req("CASE-ORG-015")
def test_a_non_member_and_an_unknown_organization_are_answered_alike(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    stranger_id, address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(create_account(cloned_database)[0], "owner")]
    )
    sign_in(api, address)

    foreign = invite(api, organization_id, "guest@example.org")
    unknown = invite(api, new_id(), "guest@example.org")

    assert (foreign.status_code, unknown.status_code) == (404, 404)
    assert foreign.json()["code"] == unknown.json()["code"] == "not_found"
    assert stranger_id not in roles_of(cloned_database, organization_id)
    assert invitation_rows(cloned_database) == []


@pytest.mark.req("CASE-ORG-016")
def test_nobody_is_invited_into_a_personal_organization(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    account_id, address = create_account(cloned_database)
    organization_id = personal_organization(cloned_database, account_id)
    sign_in(api, address)

    response = invite(api, organization_id, "guest@example.org")

    assert (response.status_code, response.json()["code"]) == (409, "conflict")
    assert invitation_rows(cloned_database) == []


@pytest.mark.req("CASE-ORG-016")
def test_an_open_invitation_blocks_a_second_one_until_it_expires(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, address, first_token = owner_with_pending_invitation(
        api, cloned_database
    )

    second = invite(api, organization_id, address.upper())
    owner_query(cloned_database, "UPDATE invitations SET expires_at = now() - interval '1 minute'")
    third = invite(api, organization_id, address, "admin")

    assert (second.status_code, third.status_code) == (409, 201)
    rows = invitation_rows(cloned_database)
    # The expired one is closed, the new one is open; the old link is dead.
    assert [(row[3], row[4]) for row in rows] == [(False, True), (False, False)]
    assert lookup(api, first_token).status_code == 400
    assert lookup(api, tokens_in_outbox(cloned_database)[-1]).json()["role"] == "admin"


@pytest.mark.req("CASE-ORG-017")
def test_a_bad_address_a_bad_language_and_a_missing_public_url_are_refused(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    with build_api(cloned_database) as client:
        sign_in(client, address)
        bad_address = invite(client, organization_id, "not an address")
        bad_language = invite(client, organization_id, "guest@example.org", language="de")
        bad_role = invite(client, organization_id, "guest@example.org", "boss")
    with build_api(cloned_database, public_url=None) as client:
        sign_in(client, address)
        no_public_url = invite(client, organization_id, "guest@example.org")

    assert [r.status_code for r in (bad_address, bad_language, bad_role)] == [422, 422, 422]
    assert bad_address.json()["errors"][0]["location"] == ["body", "email"]
    assert bad_language.json()["errors"][0]["location"] == ["body", "language"]
    assert no_public_url.status_code == 503
    assert invitation_rows(cloned_database) == []


@pytest.mark.req("CASE-ORG-018")
def test_sending_is_limited_per_sender_and_organization(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, address = create_account(cloned_database)
    other_id, other_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner"), (other_id, "owner")])
    with build_api(cloned_database, rate_limit_invitation_max=2) as client:
        sign_in(client, address)
        statuses = [
            invite(client, organization_id, f"guest{n}@example.org").status_code for n in range(3)
        ]
        limited = invite(client, organization_id, "guest9@example.org")
        client.cookies.clear()
        sign_in(client, other_address)
        other_sender = invite(client, organization_id, "guest8@example.org")

    assert statuses == [201, 201, 429]
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1
    # Another sender has a quota of their own; the refused ones sent nothing.
    assert other_sender.status_code == 201
    assert len(tokens_in_outbox(cloned_database)) == 3


@pytest.mark.req("CASE-ORG-018")
def test_a_sender_is_limited_across_all_their_organizations(
    cloned_database: ClonedDatabase,
) -> None:
    owner_id, address = create_account(cloned_database)
    first = team_organization(cloned_database, [(owner_id, "owner")])
    second = team_organization(cloned_database, [(owner_id, "owner")])
    with build_api(cloned_database, rate_limit_invitation_sender_max=2) as client:
        sign_in(client, address)
        statuses = [
            invite(client, organization, f"guest{n}@example.org").status_code
            for n, organization in enumerate((first, second, first))
        ]

    # Each organization is far from its own limit: the third answer is the sender's.
    assert statuses == [201, 201, 429]
    assert len(tokens_in_outbox(cloned_database)) == 2


@pytest.mark.req("CASE-ORG-019")
def test_a_link_shows_what_it_offers_to_anyone_who_holds_it(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    _org, _owner, address, token = owner_with_pending_invitation(api, cloned_database, "admin")
    api.cookies.clear()

    seen = lookup(api, token)

    assert seen.status_code == 200
    body = seen.json()
    assert (body["organization_name"], body["email"], body["role"]) == ("Acme", address, "admin")
    assert seen.headers["cache-control"] == "no-store"
    # Reading changes nothing: the invitation stays open.
    assert [(row[3], row[4]) for row in invitation_rows(cloned_database)] == [(False, False)]


@pytest.mark.req("CASE-ORG-020")
def test_the_invited_account_accepts_once_and_gets_the_role(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, owner_id, address, token = owner_with_pending_invitation(
        api, cloned_database, "admin"
    )
    guest_id, _ = create_account(cloned_database, address)

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        first = accept(guest, token)
        second = accept(guest, token)

    assert first.status_code == 200
    assert first.json() == {"organization_id": organization_id, "role": "admin"}
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner", guest_id: "admin"}
    assert [(row[3], row[4]) for row in invitation_rows(cloned_database)] == [(True, False)]
    # The link is single-use: the second try is the same refusal as any dead link.
    assert (second.status_code, second.json()["code"]) == (400, "invalid_link")
    assert lookup(api, token).status_code == 400


@pytest.mark.req("CASE-ORG-020")
def test_another_address_cannot_accept_and_leaves_the_invitation_open(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, owner_id, address, token = owner_with_pending_invitation(api, cloned_database)
    _stranger_id, stranger_address = create_account(cloned_database)
    guest_id, _ = create_account(cloned_database, address)

    with build_api(cloned_database) as stranger:
        sign_in(stranger, stranger_address)
        refused = accept(stranger, token)
    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        accepted = accept(guest, token)

    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert accepted.status_code == 200
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner", guest_id: "member"}


@pytest.mark.req("CASE-ORG-020")
def test_accepting_needs_a_session_and_an_account_already_in_is_not_added_twice(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, owner_id, address, token = owner_with_pending_invitation(api, cloned_database)
    guest_id, _ = create_account(cloned_database, address)
    add_membership(cloned_database, organization_id, guest_id, "member")

    with build_api(cloned_database) as guest:
        anonymous = accept(guest, token)
        sign_in(guest, address)
        already = accept(guest, token)

    assert anonymous.status_code == 401
    assert (already.status_code, already.json()["code"]) == (409, "conflict")
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner", guest_id: "member"}
    assert [(row[3], row[4]) for row in invitation_rows(cloned_database)] == [(False, False)]


@pytest.mark.req("CASE-ORG-021")
def test_an_unknown_expired_revoked_or_used_link_says_nothing_more(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, address, expired = owner_with_pending_invitation(api, cloned_database)
    owner_query(cloned_database, "UPDATE invitations SET expires_at = now() - interval '1 second'")
    assert invite(api, organization_id, "other@example.org").status_code == 201
    revoked_token = tokens_in_outbox(cloned_database)[-1]
    ((revoked_id,),) = owner_query(
        cloned_database, "SELECT id FROM invitations WHERE email = 'other@example.org'"
    )
    assert (
        api.delete(f"{ORGANIZATIONS}/{organization_id}/invitations/{revoked_id}").status_code == 204
    )
    create_account(cloned_database, address)

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        answers = [
            (call(guest, token))
            for call in (lookup, accept)
            for token in (expired, revoked_token, "x" * 43, "short", "")
        ]

    assert {response.status_code for response in answers} == {400}
    # The same problem each time: no body says which of the cases it was.
    assert {(r.json()["code"], r.json()["title"]) for r in answers} == {
        ("invalid_link", "Invalid link")
    }
    assert len(roles_of(cloned_database, organization_id)) == 1


@pytest.mark.req("CASE-ORG-022")
def test_a_sender_who_lost_the_right_to_invite_leaves_no_way_in(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_id, owner_address = create_account(cloned_database)
    sender_id, sender_address = create_account(cloned_database)
    organization_id = team_organization(
        cloned_database, [(owner_id, "owner"), (sender_id, "admin")]
    )
    address = "guest@example.org"
    guest_id, _ = create_account(cloned_database, address)
    sign_in(api, sender_address)
    assert invite(api, organization_id, address, "admin").status_code == 201
    token = tokens_in_outbox(cloned_database)[-1]
    # Demoted: an admin no longer manages another admin's role... as a member they invite nobody.
    owner_query(
        cloned_database,
        f"UPDATE memberships SET role = 'member' WHERE account_id = '{sender_id}'",  # noqa: S608
    )

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        shown = lookup(guest, token)
        accepted = accept(guest, token)

    assert (shown.status_code, accepted.status_code) == (400, 400)
    assert guest_id not in roles_of(cloned_database, organization_id)
    # The owner sends it again, the sender staying demoted: the new link works, and the old one
    # stays dead.
    ((invitation_id,),) = owner_query(cloned_database, "SELECT id FROM invitations")
    with build_api(cloned_database) as owner:
        sign_in(owner, owner_address)
        resent = owner.post(f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}/resend")
    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        old_link = accept(guest, token)
        new_link = accept(guest, tokens_in_outbox(cloned_database)[-1])

    assert (resent.status_code, old_link.status_code, new_link.status_code) == (200, 400, 200)
    assert owner_query(cloned_database, "SELECT invited_by FROM invitations") == [
        (uuid.UUID(owner_id),)
    ]


@pytest.mark.req("CASE-ORG-022")
def test_an_acceptance_waits_for_the_organization_lock_and_sees_the_sender_demoted(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, address, token = owner_with_pending_invitation(api, cloned_database)
    guest_id, _ = create_account(cloned_database, address)

    async def scenario(guest: TestClient) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            # A demotion of the sender holds the organization and has not ended.
            await lock_organization(session, uuid.UUID(organization_id))
            await session.execute(sa.text("UPDATE memberships SET role = 'member'"))
            request = asyncio.create_task(asyncio.to_thread(accept, guest, token))
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, (await request).status_code

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        waited, status = asyncio.run(scenario(guest))

    assert waited
    assert status == 400
    assert guest_id not in roles_of(cloned_database, organization_id)


@pytest.mark.req("CASE-ORG-022")
def test_an_acceptance_waits_for_a_change_that_holds_the_organization_then_goes_through(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, address, token = owner_with_pending_invitation(api, cloned_database)
    guest_id, _ = create_account(cloned_database, address)

    async def scenario(guest: TestClient) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            # Another change of the organization's members holds its row and changes nothing else.
            await lock_organization(session, uuid.UUID(organization_id))
            request = asyncio.create_task(asyncio.to_thread(accept, guest, token))
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, (await request).status_code

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        waited, status = asyncio.run(scenario(guest))

    # It waited for the lock, then went through: the state it found had not changed.
    assert (waited, status) == (True, 200)
    assert guest_id in roles_of(cloned_database, organization_id)


@pytest.mark.req("CASE-ORG-020")
@pytest.mark.parametrize("attempt", range(3))
def test_two_acceptances_at_once_add_the_member_once(
    api: TestClient, cloned_database: ClonedDatabase, attempt: int
) -> None:
    organization_id, _owner, address, token = owner_with_pending_invitation(api, cloned_database)
    guest_id, _ = create_account(cloned_database, address)

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(accept, guest, token) for _ in range(2)]
            statuses = sorted(result.result().status_code for result in results)

    assert statuses == [200, 400]
    assert list(roles_of(cloned_database, organization_id)).count(guest_id) == 1


@pytest.mark.req("CASE-ORG-048")
@pytest.mark.parametrize("status", ["blocked", "being_deleted"])
def test_an_invitation_whose_sender_is_not_active_is_neither_read_nor_accepted(
    api: TestClient, cloned_database: ClonedDatabase, status: str
) -> None:
    organization_id, owner_id, address, token = owner_with_pending_invitation(api, cloned_database)
    create_account(cloned_database, address)
    # The status alone, with the invitation left open: what refuses is the check, not a revocation.
    owner_query(
        cloned_database,
        f"UPDATE accounts SET status = '{status}' WHERE id = '{owner_id}'",  # noqa: S608
    )

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        answers = [lookup(guest, token), accept(guest, token)]

    assert [answer.status_code for answer in answers] == [400, 400]
    assert [answer.json()["code"] for answer in answers] == ["invalid_link", "invalid_link"]
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner"}
    assert [(row[3], row[4]) for row in invitation_rows(cloned_database)] == [(False, False)]


@pytest.mark.req("CASE-ORG-048")
def test_an_acceptance_waits_for_a_block_of_the_sender_and_is_then_refused(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, owner_id, address, token = owner_with_pending_invitation(api, cloned_database)
    create_account(cloned_database, address)
    operator = OperatorContext("ana.martin", Environment.TEST, "a user asked for it")

    async def scenario(guest: TestClient) -> tuple[bool, int]:
        async with business_session(cloned_database) as session, session.begin():
            # The block has revoked the invitation and has not ended.
            blocked = await block_account(session, uuid.UUID(owner_id), operator, utc_now())
            assert isinstance(blocked, Done)
            request = asyncio.create_task(asyncio.to_thread(accept, guest, token))
            await asyncio.sleep(1.0)
            waited = not request.done()
        return waited, (await request).status_code

    with build_api(cloned_database) as guest:
        sign_in(guest, address)
        waited, status = asyncio.run(scenario(guest))

    assert (waited, status) == (True, 400)
    assert roles_of(cloned_database, organization_id) == {owner_id: "owner"}


@pytest.mark.req("CASE-ORG-023")
def test_sending_again_kills_the_old_link_and_the_new_one_works(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, address, old_token = owner_with_pending_invitation(
        api, cloned_database
    )
    ((invitation_id,),) = owner_query(cloned_database, "SELECT id FROM invitations")

    resent = api.post(f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}/resend")

    assert resent.status_code == 200
    assert resent.json()["id"] == str(invitation_id)
    new_token = tokens_in_outbox(cloned_database)[-1]
    assert new_token != old_token
    assert len(tokens_in_outbox(cloned_database)) == 2
    assert lookup(api, old_token).status_code == 400
    assert lookup(api, new_token).json()["email"] == address


@pytest.mark.req("CASE-ORG-023")
def test_an_expired_invitation_is_given_a_new_time_when_sent_again(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, _address, token = owner_with_pending_invitation(api, cloned_database)
    owner_query(cloned_database, "UPDATE invitations SET expires_at = now() - interval '1 day'")
    assert lookup(api, token).status_code == 400
    ((invitation_id,),) = owner_query(cloned_database, "SELECT id FROM invitations")

    assert (
        api.post(
            f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}/resend"
        ).status_code
        == 200
    )

    assert lookup(api, tokens_in_outbox(cloned_database)[-1]).status_code == 200


@pytest.mark.req("CASE-ORG-023")
def test_revoking_ends_the_invitation_and_a_closed_one_is_not_found(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, _owner, _address, token = owner_with_pending_invitation(api, cloned_database)
    ((invitation_id,),) = owner_query(cloned_database, "SELECT id FROM invitations")
    path = f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}"

    revoked = api.delete(path)
    again = api.delete(path)
    resent = api.post(f"{path}/resend")

    assert revoked.status_code == 204
    assert (again.status_code, resent.status_code) == (404, 404)
    assert lookup(api, token).status_code == 400
    assert [(row[3], row[4]) for row in invitation_rows(cloned_database)] == [(False, True)]


@pytest.mark.req("CASE-ORG-023")
def test_an_admin_cannot_manage_the_invitation_of_an_owner_and_a_member_none(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    organization_id, owner_id, _address, _token = owner_with_pending_invitation(
        api, cloned_database, "owner"
    )
    admin_id, admin_address = create_account(cloned_database)
    member_id, member_address = create_account(cloned_database)
    add_membership(cloned_database, organization_id, admin_id, "admin")
    add_membership(cloned_database, organization_id, member_id, "member")
    ((invitation_id,),) = owner_query(cloned_database, "SELECT id FROM invitations")
    path = f"{ORGANIZATIONS}/{organization_id}/invitations/{invitation_id}"

    statuses = []
    for address in (admin_address, member_address):
        with build_api(cloned_database) as client:
            sign_in(client, address)
            statuses += [client.delete(path).status_code, client.post(f"{path}/resend").status_code]

    assert statuses == [403, 403, 403, 403]
    assert owner_id in roles_of(cloned_database, organization_id)
    assert [(row[3], row[4]) for row in invitation_rows(cloned_database)] == [(False, False)]


@pytest.mark.req("CASE-ORG-024")
def test_the_application_role_cannot_change_the_address_or_the_role_of_an_invitation(
    api: TestClient, cloned_database: ClonedDatabase
) -> None:
    owner_with_pending_invitation(api, cloned_database)

    async def run(statement: str) -> None:
        async with business_session(cloned_database) as session:
            await session.execute(sa.text(statement))

    for statement in (
        "UPDATE invitations SET email = 'someone@example.org'",
        "UPDATE invitations SET role = 'owner'",
        "UPDATE invitations SET organization_id = id",
    ):
        with pytest.raises(sa.exc.DBAPIError, match="permission denied"):
            asyncio.run(run(statement))
