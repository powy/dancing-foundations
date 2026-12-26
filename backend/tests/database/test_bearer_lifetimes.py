"""The lifetimes of a bearer session, and what an email change made with one ends (ADR-0107).

What a client can see is in `conformance/auth/bearer-transport.test.ts`; here the instants of the
sessions are moved in the database, since the defaults are counted in days.
"""

import re
from datetime import datetime, timedelta
from typing import Any

import pytest
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.email_change import (
    EmailChangedEmail,
    EmailChangeEmail,
    EmailChangeOutcome,
    complete_email_change,
)
from foundation_auth.tokens import hash_token
from sqlalchemy.ext.asyncio import AsyncSession
from test_bearer_sign_in import api_with, bearer_sign_in
from test_bearer_transport import create_account
from test_sign_in import PASSPHRASE, cookie_value, new_address, sign_in

from app.core.clock import utc_now
from app.platform.accounts import auth_emails, email_change_routes

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

ACCOUNT = "/api/account"
CHANGE = "/api/auth/email-change"
COMPLETE = "/api/auth/email-change/complete"
LINK = re.compile(r"/confirm-email#token=([A-Za-z0-9_-]{43})")

type Headers = dict[str, str]


def bearer_session(api: TestClient, address: str) -> Headers:
    return {"Authorization": f"Bearer {bearer_sign_in(api, address).json()['token']}"}


def cookie_session(api: TestClient, address: str) -> Headers:
    response = sign_in(api, address)
    # The client would send its cookie beside a token, which is refused: each request names its own.
    api.cookies.clear()
    return {"Cookie": f"session={cookie_value(response)}"}


def status_of(api: TestClient, session: Headers) -> int:
    status: int = api.get(ACCOUNT, headers=session).status_code
    return status


def age_sessions(database: ClonedDatabase, *, last_seen: str, expires_in: str) -> None:
    owner_query(
        database,
        f"UPDATE sessions SET last_seen_at = now() - interval '{last_seen}',"  # noqa: S608
        f" expires_at = now() + interval '{expires_in}'",
    )


@pytest.mark.req("MOB-R11")
@pytest.mark.req("CASE-MOBILE-004")
def test_a_bearer_session_expires_a_year_after_its_sign_in(cloned_database: ClonedDatabase) -> None:
    address = new_address()
    create_account(cloned_database, address)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        before = utc_now()
        body = bearer_sign_in(api, address).json()
        after = utc_now()

    year = timedelta(days=365)
    assert before + year <= datetime.fromisoformat(body["expires_at"]) <= after + year


@pytest.mark.req("MOB-R11")
@pytest.mark.req("CASE-MOBILE-004")
@pytest.mark.parametrize(
    ("last_seen", "expires_in", "bearer_status", "cookie_status"),
    [
        ("13 days", "1 day", 200, 200),
        ("15 days", "1 day", 200, 401),
        ("89 days", "1 day", 200, 401),
        ("91 days", "1 day", 401, 401),
        ("1 minute", "-1 second", 401, 401),
    ],
)
def test_each_transport_has_its_own_idle_lifetime_and_none_outlives_its_expiry(
    cloned_database: ClonedDatabase,
    last_seen: str,
    expires_in: str,
    bearer_status: int,
    cookie_status: int,
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        by_bearer = bearer_session(api, address)
        by_cookie = cookie_session(api, address)
        age_sessions(cloned_database, last_seen=last_seen, expires_in=expires_in)

        assert (status_of(api, by_bearer), status_of(api, by_cookie)) == (
            bearer_status,
            cookie_status,
        )


@pytest.mark.req("CASE-MOBILE-004")
def test_a_cookie_sign_in_still_lasts_90_days(cloned_database: ClonedDatabase) -> None:
    address = new_address()
    create_account(cloned_database, address)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        response = sign_in(api, address)

    assert "Max-Age=7776000;" in response.headers["set-cookie"]


@pytest.mark.req("CASE-MOBILE-004")
def test_a_reauthentication_reads_the_bearer_lifetimes_too(cloned_database: ClonedDatabase) -> None:
    address = new_address()
    create_account(cloned_database, address)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        by_bearer = bearer_session(api, address)
        by_cookie = cookie_session(api, address)
        age_sessions(cloned_database, last_seen="15 days", expires_in="1 day")
        statuses = [
            api.post(
                "/api/auth/reauthenticate", json={"password": PASSPHRASE}, headers=session
            ).status_code
            for session in (by_bearer, by_cookie)
        ]

    assert statuses == [204, 401]


def ask_email_change(
    api: TestClient, database: ClonedDatabase, session: Headers, address: str
) -> str:
    """Ask for `address` and return the token of the link sent there."""
    assert api.post(CHANGE, json={"email": address}, headers=session).status_code == 202
    ((body,),) = owner_query(
        database,
        f"SELECT text_body FROM email_outbox WHERE recipient = '{address}'",  # noqa: S608
    )
    found = LINK.search(str(body))
    assert found is not None
    return found.group(1)


@pytest.mark.req("MOB-R11")
@pytest.mark.req("CASE-MOBILE-005")
def test_an_email_change_confirmed_with_a_bearer_token_keeps_that_session_alone(
    cloned_database: ClonedDatabase,
) -> None:
    address, someone, wanted = new_address(), new_address(), new_address()
    create_account(cloned_database, address)
    create_account(cloned_database, someone)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        current = bearer_session(api, address)
        others = [bearer_session(api, address), cookie_session(api, address)]
        of_someone = bearer_session(api, someone)
        link = ask_email_change(api, cloned_database, current, wanted)

        response = api.post(COMPLETE, json={"token": link}, headers=current)

        assert response.status_code == 204
        assert api.get(ACCOUNT, headers=current).json()["email"] == wanted
        assert [status_of(api, other) for other in others] == [401, 401]
        assert status_of(api, of_someone) == 200

    # The token is not rotated: the session that made the change is the one that is left.
    token = current["Authorization"].removeprefix("Bearer ")
    stored = owner_query(
        cloned_database,
        "SELECT s.token_hash FROM sessions s JOIN accounts a ON a.id = s.account_id"  # noqa: S608
        f" WHERE a.email = '{wanted}'",
    )
    assert stored == [(hash_token(token),)]


@pytest.mark.req("CASE-MOBILE-005")
@pytest.mark.parametrize("carried", ["nothing", "cookie", "expired", "another account", "off"])
def test_an_email_change_confirmed_without_a_bearer_session_of_the_account_ends_no_session(
    cloned_database: ClonedDatabase, carried: str
) -> None:
    address, someone, wanted = new_address(), new_address(), new_address()
    create_account(cloned_database, address)
    create_account(cloned_database, someone)

    with (
        api_with(cloned_database, bearer_sessions_enabled=True) as api,
        api_with(cloned_database, bearer_sessions_enabled=False) as api_off,
    ):
        expired = bearer_session(api, address)
        age_sessions(cloned_database, last_seen="91 days", expires_in="1 day")
        current = bearer_session(api, address)
        by_cookie = cookie_session(api, address)
        link = ask_email_change(api, cloned_database, current, wanted)
        sent: Headers = {
            "nothing": {},
            "cookie": by_cookie,
            "expired": expired,
            "another account": bearer_session(api, someone),
            "off": current,
        }[carried]

        completing = api_off if carried == "off" else api
        response = completing.post(COMPLETE, json={"token": link}, headers=sent)

        assert response.status_code == 204
        assert (status_of(api, current), status_of(api, by_cookie)) == (200, 200)


@pytest.mark.req("CASE-MOBILE-005")
def test_a_refused_email_change_ends_no_session(cloned_database: ClonedDatabase) -> None:
    address, wanted = new_address(), new_address()
    create_account(cloned_database, address)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        current, other = bearer_session(api, address), bearer_session(api, address)
        link = ask_email_change(api, cloned_database, current, wanted)
        create_account(cloned_database, wanted)

        taken = api.post(COMPLETE, json={"token": link}, headers=current)
        unknown = api.post(COMPLETE, json={"token": "A" * 43}, headers=current)

        assert (taken.status_code, unknown.status_code) == (409, 400)
        assert (status_of(api, current), status_of(api, other)) == (200, 200)


@pytest.mark.req("CASE-MOBILE-005")
def test_an_email_change_that_fails_at_its_last_step_ends_no_session(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    address, wanted = new_address(), new_address()
    create_account(cloned_database, address)
    queue = auth_emails.OutboxEmails.queue

    async def fail_on_the_notice(
        port: auth_emails.OutboxEmails, session: AsyncSession, email: EmailChangeEmail
    ) -> None:
        if isinstance(email, EmailChangedEmail):
            message = "a failure of the test"
            raise RuntimeError(message)
        await queue(port, session, email)

    monkeypatch.setattr(auth_emails.OutboxEmails, "queue", fail_on_the_notice)
    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        current, other = bearer_session(api, address), bearer_session(api, address)
        link = ask_email_change(api, cloned_database, current, wanted)

        with pytest.raises(RuntimeError):
            api.post(COMPLETE, json={"token": link}, headers=current)

        assert api.get(ACCOUNT, headers=other).json()["email"] == address
        assert status_of(api, current) == 200


@pytest.mark.req("CASE-MOBILE-005")
def test_a_refused_email_change_records_no_use_of_the_session(
    cloned_database: ClonedDatabase,
) -> None:
    address, wanted = new_address(), new_address()
    create_account(cloned_database, address)
    recorded = (
        "SELECT s.last_seen_at, a.last_active_at, a.inactivity_warned_at"
        " FROM sessions s JOIN accounts a ON a.id = s.account_id"
    )

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        current = bearer_session(api, address)
        link = ask_email_change(api, cloned_database, current, wanted)
        create_account(cloned_database, wanted)
        # Its next use is due to be recorded.
        age_sessions(cloned_database, last_seen="3 days", expires_in="1 day")
        owner_query(
            cloned_database,
            "UPDATE accounts SET last_active_at = now() - interval '3 days',"
            " inactivity_warned_at = now() - interval '1 day'",
        )
        before = owner_query(cloned_database, recorded)

        taken = api.post(COMPLETE, json={"token": link}, headers=current)
        unknown = api.post(COMPLETE, json={"token": "A" * 43}, headers=current)

    assert (taken.status_code, unknown.status_code) == (409, 400)
    assert owner_query(cloned_database, recorded) == before


@pytest.mark.req("CASE-MOBILE-005")
def test_a_bearer_session_ended_while_the_change_is_confirmed_ends_no_other(
    cloned_database: ClonedDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    address, wanted = new_address(), new_address()
    create_account(cloned_database, address)

    async def complete_after_a_sign_out(*arguments: Any) -> EmailChangeOutcome:
        owner_query(cloned_database, "DELETE FROM sessions WHERE client_name = 'signed out'")
        return await complete_email_change(*arguments)

    monkeypatch.setattr(email_change_routes, "complete_email_change", complete_after_a_sign_out)
    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        other = bearer_session(api, address)
        signed_in = bearer_sign_in(api, address, client_name="signed out").json()
        current = {"Authorization": f"Bearer {signed_in['token']}"}
        link = ask_email_change(api, cloned_database, current, wanted)

        response = api.post(COMPLETE, json={"token": link}, headers=current)

        assert response.status_code == 204
        assert api.get(ACCOUNT, headers=other).json()["email"] == wanted
