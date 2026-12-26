"""The registry of audit actions: each code, the details it allows and who may see it (ADR-0077).

An event is written only under a code declared here, with exactly the details the code allows,
validated like any input (ADR-0047). No raw payload, no free text, no copy of personal data: an
address, a name or a token is never a detail, and the people involved are referenced by
identifier. A feature that adds a sensitive action adds its code here in the same change; the
operations' codes (`ops.*`, which require a `reason`) are declared below: the operations command
line writes them (ADR-0074).
"""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

RoleName = Literal["owner", "admin", "member"]


class Details(BaseModel):
    """What an action may say about itself: a subclass lists its allowed fields, nothing else."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class NoDetails(Details):
    """An action that says nothing beyond its code, its actor and its target."""


class RoleDetails(Details):
    """The role an invitation offers, or the role a membership held or now holds."""

    role: RoleName


class RoleChangeDetails(Details):
    """A role change: the role held before and the one held now."""

    previous_role: RoleName
    role: RoleName


class SecondFactorDetails(Details):
    """Which kind of code proved an operator's second factor."""

    second_factor: Literal["totp", "recovery_code"]


ExportFailure = Literal["too_large", "access_revoked", "interrupted", "error"]


class ExportFailureDetails(Details):
    """Why a data export was not delivered: a reason from a closed list, never a message."""

    reason: ExportFailure


# A handle the operator declares: lowercase letters, digits, dots, dashes and underscores. It is
# never an address or a name, so the line copies no personal data (ADR-0077).
OperatorName = Annotated[str, StringConstraints(pattern=r"[a-z0-9][a-z0-9._-]{0,63}")]
# The reason is mandatory and free text (ADR-0074, point 3): the command's help tells the
# operator to write no personal data in it.
Reason = Annotated[str, StringConstraints(min_length=3, max_length=500)]


class OperationDetails(Details):
    """What every operations action records: who declared acting, where, and why (ADR-0074)."""

    operator: OperatorName
    # How the identity was established: for now only what the operator declared.
    identity: Literal["declared"]
    environment: Literal["development", "test", "production"]
    reason: Reason


class JobOperationDetails(OperationDetails):
    """An operation on a job: the engine's identifier, which is a number, and the task's name."""

    job_id: int
    task: str


OperatorRoleName = Literal["support", "operations", "lead"]


class OperatorRoleOperationDetails(OperationDetails):
    """An operation that gives an operator a role: the role given (ADR-0117)."""

    role: OperatorRoleName


@dataclass(frozen=True)
class AuditAction:
    """One declared action: its stable code, its details, its visibility and its label."""

    code: str
    details: type[Details]
    # Whether an organization's owners may see it on the Activity page (ADR-0077, point 8).
    customer_visible: bool
    # The key of the translated label (ADR-0076); the Activity page resolves it, no text here.
    label_key: str


def _action(code: str, details: type[Details], *, customer_visible: bool) -> AuditAction:
    return AuditAction(code, details, customer_visible, f"audit.action.{code}")


ORGANIZATION_CREATED = _action("organization.created", NoDetails, customer_visible=True)
ORGANIZATION_RENAMED = _action("organization.renamed", NoDetails, customer_visible=True)
# Not visible to customers: the organization no longer exists (ADR-0077, point 5).
ORGANIZATION_DELETED = _action("organization.deleted", NoDetails, customer_visible=False)
MEMBERSHIP_INVITED = _action("membership.invited", RoleDetails, customer_visible=True)
# The invitation is the target and the role it offers the only detail: never the address.
MEMBERSHIP_INVITATION_RESENT = _action(
    "membership.invitation_resent", RoleDetails, customer_visible=True
)
MEMBERSHIP_INVITATION_REVOKED = _action(
    "membership.invitation_revoked", RoleDetails, customer_visible=True
)
MEMBERSHIP_INVITATION_ACCEPTED = _action(
    "membership.invitation_accepted", RoleDetails, customer_visible=True
)
MEMBERSHIP_ROLE_CHANGED = _action(
    "membership.role_changed", RoleChangeDetails, customer_visible=True
)
MEMBERSHIP_REMOVED = _action("membership.removed", RoleDetails, customer_visible=True)
MEMBERSHIP_LEFT = _action("membership.left", RoleDetails, customer_visible=True)
# An account spans several organizations, so none of the three is visible to one organization's owners
# (ADR-0077). These carry the `operation_id` that links the request to its completion.
ACCOUNT_DELETION_REQUESTED = _action(
    "account.deletion_requested", NoDetails, customer_visible=False
)
ACCOUNT_DELETION_COMPLETED = _action(
    "account.deletion_completed", NoDetails, customer_visible=False
)
# The task gave up after its last retry: the account stays blocked and a periodic task queues the
# completion again with a new `operation_id`, so one event is written each time it gives up.
ACCOUNT_DELETION_FAILED = _action("account.deletion_failed", NoDetails, customer_visible=False)

# The data export of an account (C08): the organization is the account's personal one, so its
# owner (the person) reads them on the Activity page; the request and its outcome carry the
# `operation_id` that links them.
EXPORT_REQUESTED = _action("export.requested", NoDetails, customer_visible=True)
EXPORT_COMPLETED = _action("export.completed", NoDetails, customer_visible=True)
EXPORT_FAILED = _action("export.failed", ExportFailureDetails, customer_visible=True)

# The operations' actions (ADR-0074): never visible to a customer. A job is asked for, not done:
# the queue's tables are the engine's own, so the event says the operator asked, before the engine
# acts; the command then reports what the engine did.
OPS_ACCOUNT_BLOCKED = _action("ops.account_blocked", OperationDetails, customer_visible=False)
OPS_ACCOUNT_UNBLOCKED = _action("ops.account_unblocked", OperationDetails, customer_visible=False)
OPS_SESSIONS_REVOKED = _action("ops.sessions_revoked", OperationDetails, customer_visible=False)
OPS_ACCOUNT_DELETION_STARTED = _action(
    "ops.account_deletion_started", OperationDetails, customer_visible=False
)
OPS_JOB_RETRY_REQUESTED = _action(
    "ops.job_retry_requested", JobOperationDetails, customer_visible=False
)
OPS_JOB_CANCEL_REQUESTED = _action(
    "ops.job_cancel_requested", JobOperationDetails, customer_visible=False
)
OPS_OPERATOR_INVITED = _action(
    "ops.operator_invited", OperatorRoleOperationDetails, customer_visible=False
)
OPS_OPERATOR_ACCESS_RESET = _action(
    "ops.operator_access_reset", OperationDetails, customer_visible=False
)

# What an operator does to their own access (ADR-0116): it touches no customer, so no organization
# reads it and no reason is asked (ADR-0117). The operator is the actor and the target.
ACCESS_OPERATOR_INVITATION_ACCEPTED = _action(
    "access.operator_invitation_accepted", NoDetails, customer_visible=False
)
ACCESS_OPERATOR_ENROLLED = _action("access.operator_enrolled", NoDetails, customer_visible=False)
ACCESS_OPERATOR_SIGNED_IN = _action(
    "access.operator_signed_in", SecondFactorDetails, customer_visible=False
)
ACCESS_OPERATOR_PASSWORD_CHANGED = _action(
    "access.operator_password_changed", NoDetails, customer_visible=False
)
ACCESS_OPERATOR_AUTHENTICATOR_ADDED = _action(
    "access.operator_authenticator_added", NoDetails, customer_visible=False
)
ACCESS_OPERATOR_AUTHENTICATOR_REMOVED = _action(
    "access.operator_authenticator_removed", NoDetails, customer_visible=False
)
ACCESS_OPERATOR_RECOVERY_CODES_REPLACED = _action(
    "access.operator_recovery_codes_replaced", NoDetails, customer_visible=False
)
ACCESS_OPERATOR_SESSIONS_REVOKED = _action(
    "access.operator_sessions_revoked", NoDetails, customer_visible=False
)

AUDIT_ACTIONS: dict[str, AuditAction] = {
    action.code: action
    for action in (
        ORGANIZATION_CREATED,
        ORGANIZATION_RENAMED,
        ORGANIZATION_DELETED,
        MEMBERSHIP_INVITED,
        MEMBERSHIP_INVITATION_RESENT,
        MEMBERSHIP_INVITATION_REVOKED,
        MEMBERSHIP_INVITATION_ACCEPTED,
        MEMBERSHIP_ROLE_CHANGED,
        MEMBERSHIP_REMOVED,
        MEMBERSHIP_LEFT,
        ACCOUNT_DELETION_REQUESTED,
        ACCOUNT_DELETION_COMPLETED,
        ACCOUNT_DELETION_FAILED,
        EXPORT_REQUESTED,
        EXPORT_COMPLETED,
        EXPORT_FAILED,
        OPS_ACCOUNT_BLOCKED,
        OPS_ACCOUNT_UNBLOCKED,
        OPS_SESSIONS_REVOKED,
        OPS_ACCOUNT_DELETION_STARTED,
        OPS_JOB_RETRY_REQUESTED,
        OPS_JOB_CANCEL_REQUESTED,
        OPS_OPERATOR_INVITED,
        OPS_OPERATOR_ACCESS_RESET,
        ACCESS_OPERATOR_INVITATION_ACCEPTED,
        ACCESS_OPERATOR_ENROLLED,
        ACCESS_OPERATOR_SIGNED_IN,
        ACCESS_OPERATOR_PASSWORD_CHANGED,
        ACCESS_OPERATOR_AUTHENTICATOR_ADDED,
        ACCESS_OPERATOR_AUTHENTICATOR_REMOVED,
        ACCESS_OPERATOR_RECOVERY_CODES_REPLACED,
        ACCESS_OPERATOR_SESSIONS_REVOKED,
    )
}
