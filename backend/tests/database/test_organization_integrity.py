"""The database holds a reference between organization tables to its own organization (ADR-0044).

Each test works on its own copy of the migrated database and writes as the owner role. No business
table exists yet, so a table made inside the test stands for one: it references the memberships
the way every organization table references another, by a composite foreign key.
"""

import uuid

import pytest
from database_access import owner_query
from database_server import ClonedDatabase
from sqlalchemy.exc import IntegrityError

pytestmark = [pytest.mark.database, pytest.mark.real_commit]


def add_account(database: ClonedDatabase, email: str) -> uuid.UUID:
    identifier = uuid.uuid7()
    owner_query(
        database,
        f"INSERT INTO accounts (id, email, email_verified_at) VALUES ('{identifier}', '{email}', now())",  # noqa: S608
    )
    return identifier


def add_organization(database: ClonedDatabase, name: str) -> uuid.UUID:
    identifier = uuid.uuid7()
    owner_query(
        database,
        f"INSERT INTO organizations (id, is_personal, name) VALUES ('{identifier}', false, '{name}')",  # noqa: S608
    )
    return identifier


def add_membership(
    database: ClonedDatabase, organization: uuid.UUID, account: uuid.UUID, role: str = "member"
) -> uuid.UUID:
    identifier = uuid.uuid7()
    owner_query(
        database,
        "INSERT INTO memberships (id, organization_id, account_id, role) "  # noqa: S608
        f"VALUES ('{identifier}', '{organization}', '{account}', '{role}')",
    )
    return identifier


def add_referring_table(database: ClonedDatabase) -> None:
    owner_query(
        database,
        """
        CREATE TABLE test_assignments (
            id uuid PRIMARY KEY,
            organization_id uuid NOT NULL REFERENCES organizations (id),
            membership_id uuid NOT NULL,
            FOREIGN KEY (organization_id, membership_id)
                REFERENCES memberships (organization_id, id)
        )
        """,
    )


def assign(database: ClonedDatabase, organization: uuid.UUID, membership: uuid.UUID) -> None:
    owner_query(
        database,
        "INSERT INTO test_assignments (id, organization_id, membership_id) "  # noqa: S608
        f"VALUES ('{uuid.uuid7()}', '{organization}', '{membership}')",
    )


def test_a_reference_inside_its_organization_is_accepted(cloned_database: ClonedDatabase) -> None:
    account = add_account(cloned_database, "ada@example.org")
    organization = add_organization(cloned_database, "Analytical")
    membership = add_membership(cloned_database, organization, account)
    add_referring_table(cloned_database)

    assign(cloned_database, organization, membership)

    assert owner_query(cloned_database, "SELECT count(*) FROM test_assignments") == [(1,)]


def test_a_reference_to_a_row_of_another_organization_is_refused(
    cloned_database: ClonedDatabase,
) -> None:
    account = add_account(cloned_database, "ada@example.org")
    first = add_organization(cloned_database, "Analytical")
    second = add_organization(cloned_database, "Difference")
    add_membership(cloned_database, first, account)
    foreign = add_membership(cloned_database, second, account)
    add_referring_table(cloned_database)

    # The membership exists, so a plain foreign key would accept it; the composite one does not.
    with pytest.raises(IntegrityError, match="test_assignments_organization_id_membership_id_fkey"):
        assign(cloned_database, first, foreign)

    assert owner_query(cloned_database, "SELECT count(*) FROM test_assignments") == [(0,)]


def test_an_account_has_one_membership_per_organization(cloned_database: ClonedDatabase) -> None:
    account = add_account(cloned_database, "ada@example.org")
    organization = add_organization(cloned_database, "Analytical")
    add_membership(cloned_database, organization, account)

    with pytest.raises(IntegrityError, match="uq_memberships_organization_id_account_id"):
        add_membership(cloned_database, organization, account, "admin")


def test_an_unknown_role_is_refused(cloned_database: ClonedDatabase) -> None:
    account = add_account(cloned_database, "ada@example.org")
    organization = add_organization(cloned_database, "Analytical")

    with pytest.raises(IntegrityError, match="ck_memberships_role_is_known"):
        add_membership(cloned_database, organization, account, "superuser")


@pytest.mark.parametrize("role", ["owner", "admin", "member"])
def test_each_role_is_accepted(cloned_database: ClonedDatabase, role: str) -> None:
    account = add_account(cloned_database, "ada@example.org")
    organization = add_organization(cloned_database, "Analytical")

    add_membership(cloned_database, organization, account, role)

    assert owner_query(cloned_database, "SELECT role FROM memberships") == [(role,)]
