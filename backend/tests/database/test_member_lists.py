"""The lists of members and of pending invitations on a real database (C11, ADR-0045, ADR-0060).

Each test works on its own copy of the migrated database. Rows are written by the owner role, so
the order, the roles and the times are the test's to choose; the routes are driven as a signed-in
account of each role.
"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from typing import Any

import pytest
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from test_audit_events import build_api, create_account, new_id, sign_in, team_organization

from app.platform.organizations.context import find_organization_context

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

ORGANIZATIONS = "/api/orgs"


@dataclass(frozen=True)
class Caller:
    """A client signed in with `role` in `organization_id`, beside an owner who is not them."""

    client: TestClient
    organization_id: str
    account_id: str
    owner_id: str


@pytest.fixture
def signed_in_as(cloned_database: ClonedDatabase) -> Iterator[Callable[[str], Caller]]:
    """A function that signs a new account in with a role; the clients close with the test."""
    with ExitStack() as stack:

        def sign_in_with(role: str) -> Caller:
            owner_id, owner_address = create_account(cloned_database)
            account_id, address = (
                (owner_id, owner_address) if role == "owner" else create_account(cloned_database)
            )
            members = [(owner_id, "owner")] + ([] if role == "owner" else [(account_id, role)])
            organization_id = team_organization(cloned_database, members)
            client = stack.enter_context(build_api(cloned_database))
            sign_in(client, address)
            return Caller(client, organization_id, account_id, owner_id)

        yield sign_in_with


def members_path(organization_id: str) -> str:
    return f"{ORGANIZATIONS}/{organization_id}/members"


def invitations_path(organization_id: str) -> str:
    return f"{ORGANIZATIONS}/{organization_id}/invitations"


def add_member(database: ClonedDatabase, organization_id: str, role: str, minutes: int = 0) -> str:
    """A new account that joined `minutes` after now with `role`; its identifier."""
    account_id, _ = create_account(database)
    owner_query(
        database,
        "INSERT INTO memberships (id, organization_id, account_id, role, created_at) VALUES"  # noqa: S608
        f" ('{new_id()}', '{organization_id}', '{account_id}', '{role}',"
        f" now() + interval '{minutes} minutes')",
    )
    return account_id


def add_invitation(  # noqa: PLR0913 - the parts of one stored invitation, each a test's choice
    database: ClonedDatabase,
    organization_id: str,
    sender_id: str,
    minute: int,
    *,
    role: str = "member",
    state: str = "open",
    expired: bool = False,
) -> str:
    """An invitation created `minute` minutes after a fixed time; `state` is open, accepted or revoked."""
    invitation_id = new_id()
    closing = {"open": "NULL, NULL", "accepted": "now(), NULL", "revoked": "NULL, now()"}[state]
    expiry = "now() - interval '1 day'" if expired else "now() + interval '7 days'"
    owner_query(
        database,
        "INSERT INTO invitations (id, organization_id, email, role, token_hash, invited_by,"  # noqa: S608
        " language, created_at, expires_at, accepted_at, revoked_at) VALUES"
        f" ('{invitation_id}', '{organization_id}', 'guest-{new_id()}@example.org',"
        f" '{role}', decode(md5('{invitation_id}') || md5('{invitation_id}'), 'hex'),"
        f" '{sender_id}', 'en', timestamptz '2026-12-01 10:00:00+00' + interval '{minute} minutes',"
        f" {expiry}, {closing})",
    )
    return invitation_id


def read_all(client: TestClient, path: str) -> list[dict[str, Any]]:
    """Every item of a list, read two at a time by following the cursor."""
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        body = client.get(path, params=params).json()
        items += body["items"]
        cursor = body["next_cursor"]
        if cursor is None:
            return items


@pytest.mark.req("CASE-ORG-038")
def test_an_owner_may_change_and_remove_everyone_but_themselves_and_invite_every_role(
    cloned_database: ClonedDatabase, signed_in_as: Callable[[str], Caller]
) -> None:
    caller = signed_in_as("owner")
    admin_id = add_member(cloned_database, caller.organization_id, "admin")
    member_id = add_member(cloned_database, caller.organization_id, "member")
    other_owner_id = add_member(cloned_database, caller.organization_id, "owner")

    body = caller.client.get(members_path(caller.organization_id)).json()

    by_account = {item["account_id"]: item for item in body["items"]}
    assert body["role"] == "owner"
    assert body["can_invite_roles"] == ["owner", "admin", "member"]
    assert by_account[caller.account_id]["can_remove"] is False
    assert by_account[caller.account_id]["can_change_role_to"] == ["admin", "member"]
    assert by_account[admin_id]["can_remove"] is True
    assert by_account[admin_id]["can_change_role_to"] == ["owner", "member"]
    assert by_account[member_id]["can_change_role_to"] == ["owner", "admin"]
    assert by_account[other_owner_id]["can_remove"] is True


@pytest.mark.req("CASE-ORG-038")
def test_an_admin_never_touches_an_owner_and_invites_below_owner(
    cloned_database: ClonedDatabase, signed_in_as: Callable[[str], Caller]
) -> None:
    caller = signed_in_as("admin")
    member_id = add_member(cloned_database, caller.organization_id, "member")
    other_admin_id = add_member(cloned_database, caller.organization_id, "admin")

    body = caller.client.get(members_path(caller.organization_id)).json()

    by_account = {item["account_id"]: item for item in body["items"]}
    assert by_account[other_admin_id]["can_change_role_to"] == ["member"]
    assert by_account[other_admin_id]["can_remove"] is True
    owner = by_account[caller.owner_id]
    assert body["role"] == "admin"
    assert body["can_invite_roles"] == ["admin", "member"]
    assert (owner["can_change_role_to"], owner["can_remove"]) == ([], False)
    assert by_account[member_id]["can_change_role_to"] == ["admin"]
    assert by_account[member_id]["can_remove"] is True
    assert by_account[caller.account_id]["can_remove"] is False
    assert all(item["email"] is not None for item in body["items"])


@pytest.mark.req("CASE-ORG-038")
def test_a_member_reads_the_list_changes_nobody_and_does_not_see_the_addresses(
    signed_in_as: Callable[[str], Caller],
) -> None:
    caller = signed_in_as("member")

    response = caller.client.get(members_path(caller.organization_id))

    assert response.status_code == 200
    body = response.json()
    assert (body["role"], body["can_invite_roles"]) == ("member", [])
    assert {item["account_id"] for item in body["items"]} == {caller.account_id, caller.owner_id}
    for item in body["items"]:
        assert item["email"] is None
        assert item["can_change_role_to"] == []
        assert item["can_remove"] is False


@pytest.mark.req("CASE-ORG-039")
def test_the_members_hold_the_profile_name_and_the_address_of_their_own_organization_only(
    cloned_database: ClonedDatabase, signed_in_as: Callable[[str], Caller]
) -> None:
    caller = signed_in_as("owner")
    stranger_id, _ = create_account(cloned_database)
    team_organization(cloned_database, [(stranger_id, "owner")])
    owner_query(
        cloned_database,
        f"INSERT INTO profiles (account_id, display_name) VALUES ('{caller.account_id}', 'Ada')",  # noqa: S608
    )
    ((address,),) = owner_query(
        cloned_database,
        f"SELECT email FROM accounts WHERE id = '{caller.account_id}'",  # noqa: S608
    )

    response = caller.client.get(members_path(caller.organization_id))

    (item,) = response.json()["items"]
    assert (item["account_id"], item["display_name"], item["email"]) == (
        caller.account_id,
        "Ada",
        address,
    )
    assert response.json()["next_cursor"] is None


@pytest.mark.req("CASE-ORG-039")
def test_the_members_page_oldest_first_without_gap_or_repeat(
    cloned_database: ClonedDatabase, signed_in_as: Callable[[str], Caller]
) -> None:
    caller = signed_in_as("owner")
    # Two memberships older than the rest, then three that joined at the same instant: the
    # identifier alone orders those.
    older = [caller.account_id, add_member(cloned_database, caller.organization_id, "member", -5)]
    for _ in range(3):
        add_member(cloned_database, caller.organization_id, "member", 5)
    owner_query(
        cloned_database,
        "UPDATE memberships SET created_at = timestamptz '2026-12-01 10:00:00+00'"  # noqa: S608
        f" WHERE organization_id = '{caller.organization_id}'"
        f" AND account_id NOT IN ('{older[0]}', '{older[1]}')",
    )
    owner_query(
        cloned_database,
        "UPDATE memberships SET created_at = timestamptz '2026-11-01 10:00:00+00'"  # noqa: S608
        f" WHERE account_id = '{older[0]}'",
    )
    owner_query(
        cloned_database,
        "UPDATE memberships SET created_at = timestamptz '2026-11-02 10:00:00+00'"  # noqa: S608
        f" WHERE account_id = '{older[1]}'",
    )
    ties = [
        account_id
        for (account_id,) in owner_query(
            cloned_database,
            "SELECT account_id::text FROM memberships"  # noqa: S608
            f" WHERE organization_id = '{caller.organization_id}'"
            " AND created_at = timestamptz '2026-12-01 10:00:00+00' ORDER BY id",
        )
    ]

    seen = read_all(caller.client, members_path(caller.organization_id))

    assert [item["account_id"] for item in seen] == older + ties
    assert len(ties) == 3


@pytest.mark.req("CASE-ORG-039")
def test_a_cursor_of_another_list_or_organization_is_refused_and_a_removed_caller_is_not_found(
    cloned_database: ClonedDatabase, signed_in_as: Callable[[str], Caller]
) -> None:
    caller = signed_in_as("owner")
    other_organization = team_organization(cloned_database, [(caller.account_id, "owner")])
    for _ in range(2):
        add_invitation(cloned_database, caller.organization_id, caller.account_id, 1)
        add_member(cloned_database, caller.organization_id, "member")
        add_member(cloned_database, other_organization, "member")
        add_invitation(cloned_database, other_organization, caller.account_id, 1)
    client = caller.client
    org = caller.organization_id
    invitation_cursor = client.get(invitations_path(org), params={"limit": 1}).json()["next_cursor"]
    member_cursor = client.get(members_path(org), params={"limit": 1}).json()["next_cursor"]
    other_member_cursor = client.get(members_path(other_organization), params={"limit": 1}).json()[
        "next_cursor"
    ]
    other_invitation_cursor = client.get(
        invitations_path(other_organization), params={"limit": 1}
    ).json()["next_cursor"]
    assert None not in (
        invitation_cursor,
        member_cursor,
        other_member_cursor,
        other_invitation_cursor,
    )

    refused = [
        client.get(members_path(org), params={"cursor": invitation_cursor}),
        client.get(invitations_path(org), params={"cursor": member_cursor}),
        client.get(members_path(org), params={"cursor": other_member_cursor}),
        client.get(invitations_path(org), params={"cursor": other_invitation_cursor}),
        client.get(members_path(org), params={"cursor": "not-a-cursor"}),
    ]

    assert [response.status_code for response in refused] == [422] * 5
    assert refused[-1].json()["errors"][0]["location"] == ["query", "cursor"]
    # The same cursor, from its own list, is accepted.
    assert client.get(members_path(org), params={"cursor": member_cursor}).status_code == 200


@pytest.mark.req("CASE-ORG-038")
@pytest.mark.parametrize("change", ["removed", "demoted"])
def test_the_list_uses_the_membership_read_in_its_own_transaction(
    cloned_database: ClonedDatabase,
    signed_in_as: Callable[[str], Caller],
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    """The membership changes after the dependency read it: the route asks again (ADR-0054)."""
    caller = signed_in_as("owner")
    other_owner = add_member(cloned_database, caller.organization_id, "owner")
    assert other_owner
    real = find_organization_context

    async def changing_first(*arguments: Any) -> Any:
        statement = (
            "DELETE FROM memberships"  # noqa: S608
            if change == "removed"
            else "UPDATE memberships SET role = 'member'"
        )
        owner_query(
            cloned_database,
            f"{statement} WHERE account_id = '{caller.account_id}'"
            f" AND organization_id = '{caller.organization_id}'",
        )
        return await real(*arguments)

    monkeypatch.setattr(
        "app.platform.organizations.member_list_routes.find_organization_context",
        changing_first,
    )

    response = caller.client.get(members_path(caller.organization_id))

    if change == "removed":
        assert response.status_code == 404
    else:
        body = response.json()
        assert (body["role"], body["can_invite_roles"]) == ("member", [])
        assert all(item["email"] is None for item in body["items"])


@pytest.mark.req("CASE-ORG-040")
@pytest.mark.parametrize(("role", "status"), [("owner", 200), ("admin", 200), ("member", 403)])
def test_owners_and_admins_read_the_pending_invitations_and_a_member_is_refused(
    cloned_database: ClonedDatabase,
    signed_in_as: Callable[[str], Caller],
    role: str,
    status: int,
) -> None:
    caller = signed_in_as(role)
    invitation_id = add_invitation(
        cloned_database, caller.organization_id, caller.owner_id, 1, role="admin"
    )

    response = caller.client.get(invitations_path(caller.organization_id))

    assert response.status_code == status
    if status == 403:
        assert response.json()["code"] == "forbidden"
        assert invitation_id not in response.text
    else:
        assert response.headers["cache-control"] == "private, no-store"
        (item,) = response.json()["items"]
        assert set(item) == {
            "id",
            "email",
            "role",
            "invited_by",
            "created_at",
            "expires_at",
            "expired",
            "can_manage",
        }
        assert (item["id"], item["invited_by"], item["expired"]) == (
            invitation_id,
            caller.owner_id,
            False,
        )


@pytest.mark.req("CASE-ORG-040")
def test_the_list_holds_open_invitations_of_its_organization_only_expired_ones_flagged(
    cloned_database: ClonedDatabase, signed_in_as: Callable[[str], Caller]
) -> None:
    caller = signed_in_as("admin")
    organization_id, sender = caller.organization_id, caller.account_id
    other_organization = team_organization(cloned_database, [(sender, "owner")])
    open_id = add_invitation(cloned_database, organization_id, sender, 1)
    expired_id = add_invitation(cloned_database, organization_id, sender, 2, expired=True)
    owner_offer = add_invitation(cloned_database, organization_id, sender, 3, role="owner")
    add_invitation(cloned_database, organization_id, sender, 4, state="accepted")
    add_invitation(cloned_database, organization_id, sender, 5, state="revoked")
    add_invitation(cloned_database, other_organization, sender, 6)

    body = caller.client.get(invitations_path(organization_id)).json()

    assert [item["id"] for item in body["items"]] == [owner_offer, expired_id, open_id]
    by_id = {item["id"]: item for item in body["items"]}
    assert by_id[expired_id]["expired"] is True
    assert by_id[open_id]["expired"] is False
    assert (by_id[owner_offer]["can_manage"], by_id[open_id]["can_manage"]) == (False, True)
    assert "token" not in str(body)


@pytest.mark.req("CASE-ORG-041")
def test_the_invitations_page_newest_first_with_ties_broken_by_identifier(
    cloned_database: ClonedDatabase, signed_in_as: Callable[[str], Caller]
) -> None:
    caller = signed_in_as("owner")
    organization_id, sender = caller.organization_id, caller.account_id
    # Three share one minute: the identifier alone orders them.
    for minute in (1, 1, 1, 2, 3):
        add_invitation(cloned_database, organization_id, sender, minute)
    expected = [
        invitation_id
        for (invitation_id,) in owner_query(
            cloned_database, "SELECT id::text FROM invitations ORDER BY created_at DESC, id DESC"
        )
    ]

    seen = read_all(caller.client, invitations_path(organization_id))

    assert [item["id"] for item in seen] == expected
    assert len(expected) == 5
