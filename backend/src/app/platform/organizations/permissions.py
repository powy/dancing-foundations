"""The permission function: every decision about what a member may do (ADR-0045).

A route or a service asks `can()`, never a role by name. The rules come from the default content
(C11): owners do everything, admins manage members, admins and invitations but never an owner,
members use the organization and may leave. The function is pure: it takes the role the caller
holds in the organization, found by the organization context (ADR-0054), and returns a decision.
Unknown input is refused, so a new action or role is closed until a rule opens it.
"""

from enum import StrEnum


class Role(StrEnum):
    """A member's level in an organization (ADR-0044). Values are the stored ones."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class Action(StrEnum):
    """What a member may be allowed to do inside an organization."""

    ORGANIZATION_VIEW = "organization.view"
    ORGANIZATION_RENAME = "organization.rename"
    ORGANIZATION_DELETE = "organization.delete"
    # Invite, list, resend and revoke invitations. `role` of the invitation is the target role.
    INVITATION_MANAGE = "invitation.manage"
    MEMBER_LIST = "member.list"
    MEMBER_LEAVE = "member.leave"
    # Read the organization's audit events, the Activity page (ADR-0077).
    AUDIT_READ = "audit.read"
    # Files of the organization (ADR-0058): any member uploads, reads and downloads.
    FILE_VIEW = "file.view"
    FILE_UPLOAD = "file.upload"
    # The example entity (C03): any member reads, adds and edits, owners and admins delete.
    ITEM_VIEW = "item.view"
    ITEM_CREATE = "item.create"
    ITEM_UPDATE = "item.update"
    ITEM_DELETE = "item.delete"
    # Both of these act on another member: the target's current role is required.
    MEMBER_REMOVE = "member.remove"
    # Also requires the new role.
    MEMBER_CHANGE_ROLE = "member.change_role"


_EVERY_ROLE = frozenset(Role)
_OWNER_AND_ADMIN = frozenset({Role.OWNER, Role.ADMIN})
_OWNER_ONLY = frozenset({Role.OWNER})

# Actions that do not depend on another member's role.
_PLAIN_RIGHTS: dict[Action, frozenset[Role]] = {
    Action.ORGANIZATION_VIEW: _EVERY_ROLE,
    Action.ORGANIZATION_RENAME: _OWNER_AND_ADMIN,
    Action.ORGANIZATION_DELETE: _OWNER_ONLY,
    Action.MEMBER_LIST: _EVERY_ROLE,
    Action.MEMBER_LEAVE: _EVERY_ROLE,
    Action.AUDIT_READ: _OWNER_ONLY,
    Action.FILE_VIEW: _EVERY_ROLE,
    Action.FILE_UPLOAD: _EVERY_ROLE,
    Action.ITEM_VIEW: _EVERY_ROLE,
    Action.ITEM_CREATE: _EVERY_ROLE,
    Action.ITEM_UPDATE: _EVERY_ROLE,
    Action.ITEM_DELETE: _OWNER_AND_ADMIN,
}

_RANK: dict[Role, int] = {Role.MEMBER: 0, Role.ADMIN: 1, Role.OWNER: 2}


def _parse_role(value: str | Role | None) -> Role | None:
    if value is None:
        return None
    try:
        return Role(value)
    except ValueError:
        return None


def _manages(actor: Role, target: Role) -> bool:
    """An owner manages every role, an admin the roles below owner, a member none."""
    if actor is Role.OWNER:
        return True
    return actor is Role.ADMIN and target is not Role.OWNER


def can(
    role: str | Role,
    action: Action,
    *,
    target_role: str | Role | None = None,
    new_role: str | Role | None = None,
) -> bool:
    """Say whether a member holding `role` may do `action` in the organization.

    `target_role` is the role of the member acted on (removal, role change) or the role an
    invitation grants; `new_role` is the role a change gives. Nobody grants a role higher than
    their own. A missing or unknown input is a refusal. This checks rights only: the rule that an
    organization keeps its last owner is a state check made where the operation runs (ADR-0047).
    """
    actor = _parse_role(role)
    if actor is None:
        return False
    plain = _PLAIN_RIGHTS.get(action)
    if plain is not None:
        return actor in plain
    target = _parse_role(target_role)
    if target is None:
        return False
    match action:
        case Action.INVITATION_MANAGE:
            return _manages(actor, target)
        case Action.MEMBER_REMOVE:
            return _manages(actor, target)
        case Action.MEMBER_CHANGE_ROLE:
            new = _parse_role(new_role)
            return new is not None and _manages(actor, target) and _RANK[new] <= _RANK[actor]
        case _:
            return False
