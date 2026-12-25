# ruff: noqa: S608 - the SQL of these tests is built from constants of this file
"""An operator changes their own password, factors, recovery codes and sessions, on a real database
(BKO-R52, ADR-0116).

What a request shows is checked by the conformance suite (`CONF-OPS-019` to `CONF-OPS-023`); here,
what only the database, the clock or two requests at once show.
"""

import datetime as dt
from collections.abc import Callable, Iterator
from typing import cast

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi import Request
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordCheck, PasswordHashing
from foundation_auth.second_factor import current_totp_code, hash_recovery_code, read_totp_secret
from foundation_auth.sessions import SessionLifetimes
from foundation_auth.tokens import issue_token
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from test_operator_enrollment import COOKIE as ENROLLMENT_COOKIE
from test_operator_enrollment import FIXED_SECRET
from test_operator_fresh_proof import SESSION_REQUIRED, STEP_UP_REQUIRED, age_proofs
from test_operator_sign_in import (
    FACTOR,
    FACTOR_ID,
    OPERATOR_ID,
    PASSPHRASE,
    PENDING_COOKIE,
    SESSION_COOKIE,
    WRONG_PASSPHRASE,
    Enrolled,
    add_enrolled_operator,
    both_at_once,
    codes_left,
    count,
    give_password,
    post,
    read_session,
    recovery,
    refusal,
    settings_for,
    sign_in,
    suspend,
    totp,
    wait_for_time_in_window,
)

from app.backoffice import create_backoffice_app
from app.core.clock import utc_now
from app.platform.operators.fresh_proof import SessionInUse
from app.platform.operators.fresh_proof_routes import session_in_use
from app.platform.operators.sessions import SignedInOperator, find_session

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

AUTH = "/api/operator/auth"
PASSWORD = f"{AUTH}/password"
FACTORS = f"{AUTH}/factors"
ENROLL = f"{FACTORS}/totp"
CONFIRM = f"{ENROLL}/confirm"
RECOVERY_CODES = f"{AUTH}/recovery-codes"
SESSIONS = f"{AUTH}/sessions"
REVOKE_OTHERS = f"{SESSIONS}/revoke-others"
NEW_PASSPHRASE = "another passphrase for the tests"  # noqa: S105 - a made-up test value
NEW_PASSWORD = {"current_password": PASSPHRASE, "password": NEW_PASSPHRASE}
OTHER_FACTOR_ID = "018f0000-0000-7000-8000-000000000003"
SOMEONE_ELSE_ID = "018f0000-0000-7000-8000-000000000004"

ROUTES = "app.platform.operators.fresh_proof_routes"

Change = Callable[[TestClient], httpx.Response]


def delete_factor(api: TestClient, factor_id: object = FACTOR_ID) -> httpx.Response:
    return cast(httpx.Response, api.delete(f"{FACTORS}/{factor_id}"))


CHANGES: dict[str, Change] = {
    "password": lambda api: post(api, PASSWORD, NEW_PASSWORD),
    "authenticator asked for": lambda api: post(api, ENROLL),
    "authenticator confirmed": lambda api: post(api, CONFIRM, {"code": "123456"}),
    "factor removed": delete_factor,
    "recovery codes": lambda api: post(api, RECOVERY_CODES),
    "other sessions": lambda api: post(api, REVOKE_OTHERS),
}
each_change = pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES.keys())


@pytest.fixture(autouse=True)
def window_with_time_left(cloned_database: ClonedDatabase) -> None:
    wait_for_time_in_window(cloned_database)


@pytest.fixture
def operator(cloned_database: ClonedDatabase) -> Enrolled:
    return add_enrolled_operator(cloned_database)


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    application = create_backoffice_app(settings_for(cloned_database))
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


def new_client(api: TestClient) -> TestClient:
    """Another browser of the same application, which is already started."""
    return TestClient(api.app, headers=CSRF_PROOF)


def add_authenticator_row(database: ClonedDatabase) -> None:
    """A second confirmed authenticator, whose secret no test reads."""
    owner_query(
        database,
        "INSERT INTO operator_factors"
        " (id, operator_id, type, encrypted_secret, key_id, last_accepted_step)"
        f" SELECT '{OTHER_FACTOR_ID}', operator_id, type, encrypted_secret, key_id, 1"
        f" FROM operator_factors WHERE id = '{FACTOR_ID}'",
    )


def add_someone_else(database: ClonedDatabase) -> None:
    """Another active operator, with an open session and a pending sign-in."""
    for statement in (
        "INSERT INTO operators (id, email, display_name, role, status, language)"
        f" VALUES ('{SOMEONE_ELSE_ID}', 'ana@example.org', 'Ana', 'lead', 'active', 'en')",
        "INSERT INTO operator_sessions (id, operator_id, token_hash, second_factor, expires_at)"
        f" VALUES (gen_random_uuid(), '{SOMEONE_ELSE_ID}', sha256('session'), 'totp',"
        " now() + interval '12 hours')",
        "INSERT INTO operator_pending_sign_ins (id, operator_id, token_hash, expires_at)"
        f" VALUES (gen_random_uuid(), '{SOMEONE_ELSE_ID}', sha256('pending'),"
        " now() + interval '5 minutes')",
    ):
        owner_query(database, statement)


def own_events(database: ClonedDatabase) -> list[tuple[object, ...]]:
    """The events of the changes, the sign-ins left out."""
    return owner_query(
        database,
        "SELECT action, actor_type, actor_id, target_id, details::text FROM audit_events"
        " WHERE action <> 'access.operator_signed_in' ORDER BY recorded_at",
    )


def event(action: str) -> tuple[object, ...]:
    return (f"access.operator_{action}", "operator", OPERATOR_ID, OPERATOR_ID, "{}")


def stored(database: ClonedDatabase) -> list[list[tuple[object, ...]]]:
    """Everything a change of one's own access could write."""
    return [
        owner_query(database, f"SELECT * FROM {table} ORDER BY 1")
        for table in ("operator_credentials", "operator_factors", "audit_events")
    ] + [
        owner_query(database, f"SELECT id FROM {table} ORDER BY 1")
        for table in ("operator_sessions", "operator_pending_sign_ins")
    ]


@pytest.mark.req("CASE-OPS-022")
@pytest.mark.req("BKO-R52")
@each_change
def test_a_change_without_a_fresh_proof_is_refused_and_writes_nothing(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled, change: Change
) -> None:
    sign_in(new_client(api), recovery(operator.recovery_codes[0]))
    sign_in(api, recovery(operator.recovery_codes[1]))
    add_authenticator_row(cloned_database)
    age_proofs(cloned_database, "5 minutes")
    before = stored(cloned_database)

    refused = change(api)

    assert refusal(refused) == STEP_UP_REQUIRED
    assert refused.headers["cache-control"] == "no-store"
    assert stored(cloned_database) == before


@pytest.mark.req("CASE-OPS-022")
@each_change
@pytest.mark.parametrize(
    "ended", ["suspended", "signed out", "proof too old", "proof expires", "session expires"]
)
def test_a_session_that_changes_once_it_is_read_changes_nothing(  # noqa: PLR0913 - four fixtures, two inputs
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    change: Change,
    ended: str,
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    add_authenticator_row(cloned_database)
    before = stored(cloned_database)[:3]

    def then_changed(request: Request, signed_in: SignedInOperator) -> SessionInUse:
        if ended == "suspended":
            suspend(cloned_database)
        elif ended == "signed out":
            owner_query(cloned_database, "DELETE FROM operator_sessions")
        elif ended == "proof too old":
            age_proofs(cloned_database, "6 minutes")
        else:
            # The time a wait for the locks took, read once they are held.
            waited = dt.timedelta(minutes=6) if ended == "proof expires" else dt.timedelta(hours=12)
            monkeypatch.setattr(f"{ROUTES}.utc_now", lambda: utc_now() + waited)
        return session_in_use(request, signed_in)

    # Called as the block that writes opens, after the dependency let the request through.
    monkeypatch.setattr("app.platform.operators.fresh_proof_routes.session_in_use", then_changed)

    expected = STEP_UP_REQUIRED if ended.startswith("proof") else SESSION_REQUIRED
    assert refusal(change(api)) == expected
    assert stored(cloned_database)[:3] == before


@pytest.mark.req("CASE-OPS-023")
def test_a_new_password_ends_every_other_way_in_and_keeps_this_session(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    other = new_client(api)
    sign_in(other, recovery(operator.recovery_codes[0]))
    sign_in(api, recovery(operator.recovery_codes[1]))
    pending = give_password(other).cookies[PENDING_COOKIE]

    assert post(api, PASSWORD, NEW_PASSWORD).status_code == 204

    assert read_session(api).status_code == 200
    assert refusal(read_session(other)) == SESSION_REQUIRED
    other.cookies.set(PENDING_COOKIE, pending)
    assert refusal(post(other, FACTOR, totp())) == SESSION_REQUIRED
    assert count(cloned_database, "operator_pending_sign_ins") == 0
    assert own_events(cloned_database) == [event("password_changed")]
    assert refusal(give_password(other)) == (401, "unauthenticated")
    # The sixth attempt of the window: the change was counted with the sign-ins.
    assert refusal(give_password(other, NEW_PASSPHRASE)) == (429, "too_many_requests")


@pytest.mark.req("CASE-OPS-023")
@pytest.mark.req("BKO-R8")
def test_the_attempts_at_the_current_password_are_the_sign_ins(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    wrong = {**NEW_PASSWORD, "current_password": WRONG_PASSPHRASE}
    # A new password that the policy refuses is no attempt.
    assert refusal(post(api, PASSWORD, NEW_PASSWORD | {"password": "x"})) == (
        422,
        "validation_failed",
    )
    for _ in range(4):
        assert refusal(post(api, PASSWORD, wrong)) == (403, "incorrect_password")

    assert refusal(post(api, PASSWORD, NEW_PASSWORD)) == (429, "too_many_requests")
    assert refusal(give_password(new_client(api))) == (429, "too_many_requests")
    assert own_events(cloned_database) == []


@pytest.mark.req("CASE-OPS-023")
@pytest.mark.req("BKO-R8")
def test_an_attempt_at_the_current_password_is_counted_before_it_is_checked(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    counted: list[int] = []
    check = PasswordHashing.check

    async def observed(self: PasswordHashing, password: str, stored_hash: str) -> PasswordCheck:
        rows = owner_query(
            cloned_database,
            "SELECT count FROM rate_limit_counters WHERE key LIKE 'operator-password%'",
        )
        counted.extend(int(str(total)) for (total,) in rows)
        return await check(self, password, stored_hash)

    monkeypatch.setattr(PasswordHashing, "check", observed)
    wrong = {**NEW_PASSWORD, "current_password": WRONG_PASSPHRASE}
    # The client address and the operator's address, the sign-in counted in both.
    post(api, PASSWORD, wrong)
    assert counted == [2, 2]
    for _ in range(3):
        post(api, PASSWORD, wrong)
    counted.clear()

    assert refusal(post(api, PASSWORD, NEW_PASSWORD)) == (429, "too_many_requests")
    assert counted == []


@pytest.mark.req("CASE-OPS-023")
def test_a_password_replaced_while_the_current_one_is_checked_stays(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    check = PasswordHashing.check
    replaced = "UPDATE operator_credentials SET password_hash = password_hash || 'x'"

    async def then_replaced(
        self: PasswordHashing, password: str, stored_hash: str
    ) -> PasswordCheck:
        checked = await check(self, password, stored_hash)
        owner_query(cloned_database, replaced)
        return checked

    monkeypatch.setattr(PasswordHashing, "check", then_replaced)

    assert refusal(post(api, PASSWORD, NEW_PASSWORD)) == (403, "incorrect_password")
    ((kept,),) = owner_query(cloned_database, "SELECT password_hash FROM operator_credentials")
    assert str(kept).endswith("x")
    assert own_events(cloned_database) == []


@pytest.mark.req("CASE-OPS-023")
@pytest.mark.req("CASE-OPS-027")
@pytest.mark.parametrize("change", ["password", "other sessions"])
def test_ending_sessions_leaves_those_of_another_operator(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled, change: str
) -> None:
    add_someone_else(cloned_database)
    sign_in(new_client(api), recovery(operator.recovery_codes[0]))
    sign_in(api, recovery(operator.recovery_codes[1]))

    assert CHANGES[change](api).status_code == 204

    owners = "SELECT operator_id::text FROM {} ORDER BY 1"
    assert owner_query(cloned_database, owners.format("operator_sessions")) == [
        (str(OPERATOR_ID),),
        (SOMEONE_ELSE_ID,),
    ]
    assert owner_query(cloned_database, owners.format("operator_pending_sign_ins")) == [
        (SOMEONE_ELSE_ID,)
    ]


@pytest.mark.req("CASE-OPS-024")
def test_an_open_enrollment_is_served_even_beside_a_session(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    add_someone_else(cloned_database)
    enrollment = issue_token()
    owner_query(
        cloned_database,
        f"UPDATE operators SET status = 'invited' WHERE id = '{SOMEONE_ELSE_ID}'",
    )
    owner_query(
        cloned_database,
        "INSERT INTO operator_invitations"
        " (id, operator_id, token_hash, enrollment_code_hash, expires_at, accepted_at)"
        f" VALUES (gen_random_uuid(), '{SOMEONE_ELSE_ID}',"
        f" decode('{enrollment.token_hash.hex()}', 'hex'), sha256('code'), now(), now())",
    )
    api.cookies.set(ENROLLMENT_COOKIE, enrollment.value)

    own_factors = api.get(FACTORS).json()

    shown = post(api, ENROLL).json()

    assert "ana%40example.org" in shown["uri"]
    assert owner_query(
        cloned_database,
        "SELECT operator_id::text FROM operator_factors WHERE last_accepted_step IS NULL"
        " AND type = 'totp'",
    ) == [(SOMEONE_ELSE_ID,)]
    secret = read_totp_secret(shown["secret"])
    assert secret is not None
    confirmed = post(api, CONFIRM, {"code": current_totp_code(secret, utc_now())})
    assert confirmed.status_code == 200
    assert len(confirmed.json()["recovery_codes"]) == 10
    assert owner_query(
        cloned_database, f"SELECT status FROM operators WHERE id = '{SOMEONE_ELSE_ID}'"
    ) == [("active",)]
    assert [(action, str(actor)) for action, _, actor, *_ in own_events(cloned_database)] == [
        ("access.operator_enrolled", SOMEONE_ELSE_ID)
    ]
    assert api.get(FACTORS).json() == own_factors


@pytest.mark.req("CASE-OPS-024")
def test_an_authenticator_counts_only_once_it_is_confirmed(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    replaced = read_totp_secret(post(api, ENROLL).json()["secret"])
    secret = read_totp_secret(post(api, ENROLL).json()["secret"])
    assert replaced is not None
    assert secret is not None
    # Asked for twice, one waits; it is neither listed nor enough to remove the other.
    assert count(cloned_database, "operator_factors") == 3
    assert [factor["id"] for factor in api.get(FACTORS).json()["factors"]] == [str(FACTOR_ID)]
    assert refusal(delete_factor(api)) == (409, "conflict")
    assert own_events(cloned_database) == []

    confirmed = post(api, CONFIRM, {"code": current_totp_code(secret, utc_now())})

    assert (confirmed.status_code, confirmed.content) == (204, b"")
    assert codes_left(cloned_database) == 9
    assert own_events(cloned_database) == [event("authenticator_added")]
    assert delete_factor(api).status_code == 204
    assert own_events(cloned_database)[1:] == [event("authenticator_removed")]
    assert refusal(post(api, CONFIRM, {"code": "123456"})) == (403, "incorrect_second_factor")


@pytest.mark.req("CASE-OPS-024")
def test_an_added_authenticator_never_has_the_fixed_secret(
    cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    settings = settings_for(cloned_database).model_copy(
        update={"operator_fixed_totp_secret": SecretStr(FIXED_SECRET)}
    )
    with TestClient(create_backoffice_app(settings), headers=CSRF_PROOF) as api:
        sign_in(api, recovery(operator.recovery_codes[0]))

        assert post(api, ENROLL).json()["secret"] != FIXED_SECRET


@pytest.mark.req("CASE-OPS-025")
@pytest.mark.req("BKO-R52")
def test_two_removals_at_once_leave_one_authenticator(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    add_authenticator_row(cloned_database)
    cookie = {"Cookie": f"{SESSION_COOKIE}={api.cookies[SESSION_COOKIE]}"}
    api.cookies.clear()
    factors = [FACTOR_ID, OTHER_FACTOR_ID]

    def remove(index: int) -> httpx.Response:
        return cast(httpx.Response, api.delete(f"{FACTORS}/{factors[index]}", headers=cookie))

    assert both_at_once(remove) == [204, 409]
    assert len(own_events(cloned_database)) == 1


@pytest.mark.req("CASE-OPS-025")
def test_the_factor_of_another_operator_and_the_recovery_codes_are_not_found(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    add_authenticator_row(cloned_database)
    ((codes,),) = owner_query(
        cloned_database, "SELECT id FROM operator_factors WHERE type = 'recovery_codes'"
    )
    assert refusal(delete_factor(api, codes)) == (404, "not_found")
    add_someone_else(cloned_database)
    owner_query(
        cloned_database,
        f"UPDATE operator_factors SET operator_id = '{SOMEONE_ELSE_ID}'"
        f" WHERE id = '{OTHER_FACTOR_ID}'",
    )

    assert refusal(delete_factor(api, OTHER_FACTOR_ID)) == (404, "not_found")
    assert count(cloned_database, "operator_factors") == 3


@pytest.mark.req("CASE-OPS-026")
@pytest.mark.parametrize("left", ["nine", "none", "no set"])
def test_new_recovery_codes_replace_the_ones_left(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled, left: str
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    if left == "none":
        owner_query(
            cloned_database,
            "UPDATE operator_factors SET recovery_code_hashes = '{}' WHERE type = 'recovery_codes'",
        )
    if left == "no set":
        owner_query(cloned_database, "DELETE FROM operator_factors WHERE type = 'recovery_codes'")

    shown = post(api, RECOVERY_CODES).json()["recovery_codes"]

    ((hashes,),) = owner_query(
        cloned_database,
        "SELECT recovery_code_hashes FROM operator_factors WHERE type = 'recovery_codes'",
    )
    assert [bytes(one) for one in cast(list[bytes], hashes)] == [
        hash_recovery_code(code) for code in shown
    ]
    assert len(set(shown)) == 10
    assert own_events(cloned_database) == [event("recovery_codes_replaced")]


@pytest.mark.req("CASE-OPS-027")
@pytest.mark.parametrize("path", [FACTORS, SESSIONS])
def test_a_session_ended_once_it_is_found_reads_nothing(
    api: TestClient,
    cloned_database: ClonedDatabase,
    operator: Enrolled,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    async def then_ended(
        session: AsyncSession, token: str | None, lifetimes: SessionLifetimes, now: dt.datetime
    ) -> SignedInOperator | None:
        found = await find_session(session, token, lifetimes, now)
        owner_query(cloned_database, "DELETE FROM operator_sessions")
        return found

    sign_in(api, recovery(operator.recovery_codes[0]))
    monkeypatch.setattr("app.platform.operators.sign_in_routes.find_session", then_ended)

    assert refusal(cast(httpx.Response, api.get(path))) == SESSION_REQUIRED


@pytest.mark.req("CASE-OPS-027")
def test_the_sessions_shown_are_the_operators_open_ones(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    for code in operator.recovery_codes[:3]:
        sign_in(new_client(api), recovery(code))
    sign_in(api, recovery(operator.recovery_codes[3]))
    others = [
        str(identifier)
        for (identifier,) in owner_query(
            cloned_database, "SELECT id FROM operator_sessions ORDER BY created_at LIMIT 3"
        )
    ]
    for identifier, past in zip(
        others,
        (
            "last_seen_at = now() - interval '30 minutes'",
            "expires_at = now()",
            "expires_at = expires_at",
        ),
        strict=True,
    ):
        owner_query(
            cloned_database,
            f"UPDATE operator_sessions SET created_at = now() - interval '1 hour', {past}"
            f" WHERE id = '{identifier}'",
        )

    shown = api.get(SESSIONS).json()["sessions"]

    assert [(one["is_current"], one["id"] == others[2]) for one in shown] == [
        (True, False),
        (False, True),
    ]
    assert post(api, REVOKE_OTHERS).status_code == 204
    assert count(cloned_database, "operator_sessions") == 1
    assert own_events(cloned_database) == [event("sessions_revoked")]


def forbid_events(database: ClonedDatabase) -> None:
    role = make_url(database.application_url).username
    owner_query(database, f"REVOKE INSERT ON audit_events FROM {role}")


EVENTFUL = ("password", "factor removed", "recovery codes", "other sessions")


@pytest.mark.req("CASE-OPS-028")
@pytest.mark.parametrize("change", [CHANGES[name] for name in EVENTFUL], ids=EVENTFUL)
def test_an_event_that_cannot_be_written_takes_the_change_back(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled, change: Change
) -> None:
    sign_in(new_client(api), recovery(operator.recovery_codes[0]))
    sign_in(api, recovery(operator.recovery_codes[1]))
    give_password(new_client(api))
    add_authenticator_row(cloned_database)
    before = stored(cloned_database)
    forbid_events(cloned_database)

    with pytest.raises(ProgrammingError, match="audit_events"):
        change(api)

    assert stored(cloned_database) == before


@pytest.mark.req("CASE-OPS-028")
def test_an_event_that_cannot_be_written_leaves_the_authenticator_unconfirmed(
    api: TestClient, cloned_database: ClonedDatabase, operator: Enrolled
) -> None:
    sign_in(api, recovery(operator.recovery_codes[0]))
    secret = read_totp_secret(post(api, ENROLL).json()["secret"])
    assert secret is not None
    before = stored(cloned_database)
    forbid_events(cloned_database)

    with pytest.raises(ProgrammingError, match="audit_events"):
        post(api, CONFIRM, {"code": current_totp_code(secret, utc_now())})

    assert stored(cloned_database) == before
