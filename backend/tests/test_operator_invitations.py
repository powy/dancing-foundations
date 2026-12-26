"""The rules of an operator's invitation, without a database (ADR-0116, BKO-R7, BKO-R23)."""

import datetime as dt
from typing import get_args

import pytest

from app.platform.audit.api import OperatorRoleName
from app.platform.operators.api import (
    InvalidAddress,
    InvalidDisplayName,
    NewOperator,
    OperatorInvitationEmailContext,
    OperatorRole,
    new_operator,
)
from app.platform.operators.invitation_emails import (
    OperatorInvitationEmail,
    render_operator_invitation,
)

TOKEN = "T" * 43
CONTEXT = OperatorInvitationEmailContext("https://backoffice.example.org", "Dancing")


def invitation(language: str = "en") -> OperatorInvitationEmail:
    return OperatorInvitationEmail(
        recipient="lea@example.org",
        language=language,
        token=TOKEN,
        lifetime=dt.timedelta(hours=24),
    )


def test_the_role_names_of_the_audit_details_are_the_operator_roles() -> None:
    assert set(get_args(OperatorRoleName)) == {role.value for role in OperatorRole}


def test_an_operator_is_kept_with_a_normalized_address_and_a_trimmed_name() -> None:
    assert new_operator(" Lea@Example.ORG ", "  Léa Moreau ", OperatorRole.LEAD, "fr") == (
        NewOperator("lea@example.org", "Léa Moreau", OperatorRole.LEAD, "fr")
    )


@pytest.mark.parametrize(
    "address", ["", "lea", "lea@@example.org", "léa@example.org", "l\udce9a@example.org"]
)
def test_an_address_no_email_can_be_sent_to_is_refused(address: str) -> None:
    assert new_operator(address, "Léa", OperatorRole.LEAD, "en") == InvalidAddress()


@pytest.mark.parametrize("name", ["", "   ", "Léa\nMoreau", "Léa\tMoreau", "x" * 101])
def test_a_name_that_is_empty_too_long_or_on_several_lines_is_refused(name: str) -> None:
    assert new_operator("lea@example.org", name, OperatorRole.LEAD, "en") == InvalidDisplayName()


def test_a_name_of_a_hundred_characters_is_accepted() -> None:
    operator = new_operator("lea@example.org", "x" * 100, OperatorRole.LEAD, "en")

    assert isinstance(operator, NewOperator)


@pytest.mark.req("BKO-R7")
def test_the_email_carries_the_link_in_the_fragment_and_says_a_code_is_needed() -> None:
    message = render_operator_invitation(invitation(), CONTEXT)

    assert message.recipient == "lea@example.org"
    assert message.subject == "You are invited to the backoffice of Dancing"
    assert f"https://backoffice.example.org/invite#token={TOKEN}" in message.text
    assert "expires in 24 hours" in message.text
    assert "enrollment code" in message.text
    assert message.html is not None
    assert f'href="https://backoffice.example.org/invite#token={TOKEN}"' in message.html


@pytest.mark.req("BKO-R23")
def test_the_email_tells_the_operator_that_the_access_is_recorded() -> None:
    message = render_operator_invitation(invitation(), CONTEXT)

    assert "is recorded" in message.text


def test_the_email_is_in_the_language_of_the_operator() -> None:
    french = render_operator_invitation(invitation("fr"), CONTEXT)

    assert french.subject == "Vous êtes invité au backoffice de Dancing"
    assert "code d'enrôlement" in french.text


def test_a_token_is_never_in_the_representation_of_the_email() -> None:
    assert TOKEN not in repr(invitation())
