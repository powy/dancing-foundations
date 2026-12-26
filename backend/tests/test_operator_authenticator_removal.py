"""Which of an operator's authenticators can be removed (BKO-R52)."""

import uuid

import pytest

from app.platform.operators.own_access import (
    AuthenticatorNotFound,
    AuthenticatorRemovable,
    AuthenticatorRemoval,
    LastAuthenticator,
    authenticator_removal,
)

PHONE = uuid.UUID("018f0000-0000-7000-8000-000000000001")
TABLET = uuid.UUID("018f0000-0000-7000-8000-000000000002")


@pytest.mark.req("BKO-R52")
@pytest.mark.parametrize(
    ("confirmed", "removal"),
    [
        ({PHONE, TABLET}, AuthenticatorRemovable()),
        ({PHONE}, LastAuthenticator()),
        ({TABLET}, AuthenticatorNotFound()),
        (set(), AuthenticatorNotFound()),
    ],
)
def test_an_authenticator_is_removed_only_when_another_stays(
    confirmed: set[uuid.UUID], removal: AuthenticatorRemoval
) -> None:
    assert authenticator_removal(PHONE, confirmed) == removal
