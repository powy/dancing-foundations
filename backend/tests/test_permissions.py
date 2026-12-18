"""The permission function, as a table of cases (ADR-0045)."""

import pytest

from app.platform.organizations.api import Action, Role, can
from app.platform.organizations.permissions import _PLAIN_RIGHTS

OWN, ADM, MEM = Role.OWNER, Role.ADMIN, Role.MEMBER

PLAIN_CASES = [
    (Action.ORGANIZATION_VIEW, {OWN, ADM, MEM}),
    (Action.ORGANIZATION_RENAME, {OWN, ADM}),
    (Action.ORGANIZATION_DELETE, {OWN}),
    (Action.MEMBER_LIST, {OWN, ADM, MEM}),
    (Action.MEMBER_LEAVE, {OWN, ADM, MEM}),
    (Action.AUDIT_READ, {OWN}),
    (Action.FILE_VIEW, {OWN, ADM, MEM}),
    (Action.FILE_UPLOAD, {OWN, ADM, MEM}),
    (Action.ITEM_VIEW, {OWN, ADM, MEM}),
    (Action.ITEM_CREATE, {OWN, ADM, MEM}),
    (Action.ITEM_UPDATE, {OWN, ADM, MEM}),
    (Action.ITEM_DELETE, {OWN, ADM}),
]


@pytest.mark.parametrize(("action", "allowed"), PLAIN_CASES)
def test_plain_actions_by_role(action: Action, allowed: set[Role]) -> None:
    assert {role for role in Role if can(role, action)} == allowed


def test_the_table_covers_every_plain_action() -> None:
    assert {action for action, _ in PLAIN_CASES} == set(_PLAIN_RIGHTS)


# actor, target -> may invite at that role / remove a member of that role
MANAGE_CASES = [
    (OWN, OWN, True), (OWN, ADM, True), (OWN, MEM, True),
    (ADM, OWN, False), (ADM, ADM, True), (ADM, MEM, True),
    (MEM, OWN, False), (MEM, ADM, False), (MEM, MEM, False),
]  # fmt: skip


@pytest.mark.parametrize(("actor", "target", "allowed"), MANAGE_CASES)
@pytest.mark.parametrize("action", [Action.INVITATION_MANAGE, Action.MEMBER_REMOVE])
def test_managing_members_by_role(action: Action, actor: Role, target: Role, allowed: bool) -> None:
    assert can(actor, action, target_role=target) is allowed


@pytest.mark.parametrize(("actor", "target", "new", "allowed"), [
    (OWN, MEM, OWN, True), (OWN, OWN, MEM, True), (OWN, ADM, ADM, True),
    (ADM, MEM, ADM, True), (ADM, ADM, MEM, True), (ADM, MEM, OWN, False), (ADM, OWN, MEM, False),
    (MEM, MEM, MEM, False), (MEM, MEM, ADM, False),
])  # fmt: skip
def test_changing_a_role(actor: Role, target: Role, new: Role, allowed: bool) -> None:
    assert can(actor, Action.MEMBER_CHANGE_ROLE, target_role=target, new_role=new) is allowed


@pytest.mark.parametrize("action", [Action.MEMBER_REMOVE, Action.INVITATION_MANAGE])
def test_a_missing_target_is_refused(action: Action) -> None:
    assert can(OWN, action) is False


def test_a_change_without_new_role_is_refused() -> None:
    assert can(OWN, Action.MEMBER_CHANGE_ROLE, target_role=MEM) is False


def test_unknown_roles_are_refused() -> None:
    assert can("superuser", Action.ORGANIZATION_VIEW) is False
    assert can(OWN, Action.MEMBER_REMOVE, target_role="superuser") is False
    assert can(OWN, Action.MEMBER_CHANGE_ROLE, target_role=MEM, new_role="superuser") is False


def test_stored_role_strings_are_accepted() -> None:
    assert can("owner", Action.ORGANIZATION_DELETE) is True
    assert can("member", Action.ORGANIZATION_DELETE) is False
