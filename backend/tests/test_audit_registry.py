"""The registry of audit actions and the building of a line, without a database (ADR-0077)."""

import datetime as dt
import re
import uuid
from typing import get_args

import pytest
from pydantic import ValidationError

from app.platform.audit.registry import (
    AUDIT_ACTIONS,
    MEMBERSHIP_ROLE_CHANGED,
    ORGANIZATION_DELETED,
    ORGANIZATION_RENAMED,
    NoDetails,
    RoleChangeDetails,
    RoleDetails,
    RoleName,
)
from app.platform.audit.service import (
    DetailsNotAllowedError,
    Target,
    account_actor,
    event_values,
)
from app.platform.organizations.permissions import Role

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=dt.UTC)
SOMEONE = uuid.UUID("018f0000-0000-7000-8000-000000000001")


def test_the_role_names_of_the_details_are_the_roles() -> None:
    assert set(get_args(RoleName)) == {role.value for role in Role}


def test_every_action_has_a_code_of_the_form_area_dot_name_and_a_label_key() -> None:
    for code, action in AUDIT_ACTIONS.items():
        assert action.code == code
        assert re.fullmatch(r"[a-z]+\.[a-z_]+", code)
        assert action.label_key == f"audit.action.{code}"


def test_the_codes_other_than_the_operations_are_declared() -> None:
    declared = {code for code in AUDIT_ACTIONS if not code.startswith("ops.")}

    assert declared == {
        "organization.created",
        "organization.renamed",
        "organization.deleted",
        "membership.invited",
        "membership.invitation_resent",
        "membership.invitation_revoked",
        "membership.invitation_accepted",
        "membership.role_changed",
        "membership.removed",
        "membership.left",
        "account.deletion_requested",
        "account.deletion_completed",
        "account.deletion_failed",
        "export.requested",
        "export.completed",
        "export.failed",
        "access.operator_invitation_accepted",
        "access.operator_enrolled",
        "access.operator_signed_in",
        "access.operator_password_changed",
        "access.operator_authenticator_added",
        "access.operator_authenticator_removed",
        "access.operator_recovery_codes_replaced",
        "access.operator_sessions_revoked",
    }


def test_only_what_no_one_organization_owns_is_hidden_from_customers() -> None:
    """The operations codes (`ops.*`) are hidden too: their test is in `test_operations.py`."""
    hidden = {
        code
        for code, action in AUDIT_ACTIONS.items()
        if not action.customer_visible and not code.startswith("ops.")
    }

    assert hidden == {
        "organization.deleted",
        "account.deletion_requested",
        "account.deletion_completed",
        "account.deletion_failed",
        "access.operator_invitation_accepted",
        "access.operator_enrolled",
        "access.operator_signed_in",
        "access.operator_password_changed",
        "access.operator_authenticator_added",
        "access.operator_authenticator_removed",
        "access.operator_recovery_codes_replaced",
        "access.operator_sessions_revoked",
    }


def test_details_refuse_a_field_the_action_does_not_allow() -> None:
    with pytest.raises(ValidationError):
        RoleDetails(role="owner", email="a@example.org")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        RoleDetails(role="boss")  # type: ignore[arg-type]


def test_a_line_carries_the_declared_details_and_nothing_else() -> None:
    values = event_values(
        MEMBERSHIP_ROLE_CHANGED,
        account_actor(SOMEONE),
        SOMEONE,
        Target("account", SOMEONE),
        RoleChangeDetails(previous_role="member", role="admin"),
        NOW,
        None,
    )

    assert values["action"] == "membership.role_changed"
    assert values["details"] == {"previous_role": "member", "role": "admin"}
    assert (values["actor_type"], values["actor_id"]) == ("account", SOMEONE)
    assert (values["target_type"], values["target_id"]) == ("account", SOMEONE)
    assert values["occurred_at"] == NOW


def test_details_of_another_action_are_refused() -> None:
    with pytest.raises(DetailsNotAllowedError):
        event_values(
            ORGANIZATION_RENAMED,
            account_actor(SOMEONE),
            SOMEONE,
            None,
            RoleDetails(role="owner"),
            NOW,
            None,
        )


def test_an_action_with_no_details_writes_an_empty_object() -> None:
    values = event_values(
        ORGANIZATION_DELETED, account_actor(SOMEONE), SOMEONE, None, NoDetails(), NOW, None
    )

    assert values["details"] == {}
    assert values["target_type"] is None
