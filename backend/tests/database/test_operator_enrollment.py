"""An invited operator enrolls through the operators' API, on a real database (BKO-R7, ADR-0116).

Each test works on its own copy of the migrated database, invites the operator with the command
and drives the backoffice's application with a test client that runs its start-up. What a request
shows is checked by the conformance suite; here, what only the database or the clock shows. What is
read back is read as the owner role.
"""

import asyncio
import base64
import re
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier
from typing import cast

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import engine_for, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from foundation_auth.passwords import PasswordAccepted, PasswordHashParameters, check_password
from foundation_auth.second_factor import (
    EncryptedTotpSecret,
    TotpEncryptionKey,
    current_totp_code,
    decrypt_totp_secret,
    hash_recovery_code,
    read_totp_secret,
)
from foundation_auth.tokens import hash_token
from pydantic import SecretStr

from app.backoffice import create_backoffice_app
from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.operator import OperatorContext
from app.core.startup import StartupRefusedError
from app.operations import operators
from app.platform.operators.api import OperatorRole

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

ACCEPT = "/api/operator/auth/invitations/accept"
ENROLL = "/api/operator/auth/factors/totp"
CONFIRM = "/api/operator/auth/factors/totp/confirm"
COOKIE = "operator-enrollment"
PASSPHRASE = "a long passphrase for the tests"  # noqa: S105 - a made-up test value
# The published secret of RFC 6238's test vectors.
FIXED_SECRET = base64.b32encode(b"12345678901234567890").decode("ascii")
KEY = TotpEncryptionKey(b"development-operator-totp-key-32")
ADDRESS = "lea@example.org"


@dataclass(frozen=True)
class Invitation:
    token: str
    enrollment_code: str

    def body(self, password: str = PASSPHRASE) -> dict[str, str]:
        return {
            "token": self.token,
            "enrollment_code": self.enrollment_code,
            "password": password,
        }


def settings_for(database: ClonedDatabase, fixed_secret: str | None = None) -> Settings:
    return Settings(
        environment=Environment.TEST,
        database_url=SecretStr(database.application_url),
        backoffice_url="https://backoffice.example.org",
        application_name="Dancing",
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        operator_fixed_totp_secret=None if fixed_secret is None else SecretStr(fixed_secret),
    )


@pytest.fixture
def api(cloned_database: ClonedDatabase) -> Iterator[TestClient]:
    application = create_backoffice_app(settings_for(cloned_database))
    with TestClient(application, headers=CSRF_PROOF) as client:
        yield client


@pytest.fixture
def invitation(cloned_database: ClonedDatabase) -> Invitation:
    async def invite() -> str:
        engine = engine_for(cloned_database)
        try:
            result = await operators.create(
                engine,
                settings_for(cloned_database),
                OperatorContext("ana.martin", Environment.TEST, "the first operator"),
                address=ADDRESS,
                display_name="Léa",
                role=OperatorRole.LEAD,
                language=None,
                dry_run=False,
            )
        finally:
            await engine.dispose()
        return str(result.document["enrollment_code"])

    code = asyncio.run(invite())
    ((body,),) = owner_query(cloned_database, "SELECT text_body FROM email_outbox")
    link = re.search(r"/invite#token=([A-Za-z0-9_-]{43})\n", str(body))
    assert link is not None
    return Invitation(link.group(1), code)


def post(api: TestClient, path: str, body: dict[str, str] | None = None) -> httpx.Response:
    return cast(httpx.Response, api.post(path, json=body))


def enroll(api: TestClient) -> bytes:
    """Ask for an authenticator and read its secret, as the person's application does."""
    answer = post(api, ENROLL)
    assert answer.status_code == 200
    secret = read_totp_secret(answer.json()["secret"])
    assert secret is not None
    return secret


def code_of(secret: bytes) -> dict[str, str]:
    return {"code": current_totp_code(secret, utc_now())}


def actions(database: ClonedDatabase) -> list[str]:
    rows = owner_query(
        database,
        "SELECT action FROM audit_events WHERE action LIKE 'access.%' ORDER BY recorded_at",
    )
    return [str(action) for (action,) in rows]


def statuses(database: ClonedDatabase) -> list[object]:
    return [status for (status,) in owner_query(database, "SELECT status FROM operators")]


def recovery_sets(database: ClonedDatabase) -> int:
    rows = owner_query(database, "SELECT 1 FROM operator_factors WHERE type = 'recovery_codes'")
    return len(rows)


def age_acceptance(database: ClonedDatabase, age: str) -> None:
    owner_query(
        database,
        f"UPDATE operator_invitations SET accepted_at = now() - interval '{age}'",  # noqa: S608
    )


@pytest.mark.req("CASE-OPS-008")
@pytest.mark.req("BKO-R7")
def test_accepting_stores_the_password_and_uses_both_secrets_up(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    answer = post(api, ACCEPT, invitation.body())

    assert answer.status_code == 204
    ((password_hash,),) = owner_query(
        cloned_database, "SELECT password_hash FROM operator_credentials"
    )
    cheap = PasswordHashParameters(memory_kib=64, time_cost=1, parallelism=1)
    assert check_password(cheap, PASSPHRASE, str(password_hash)) == PasswordAccepted(None)
    ((stored, accepted),) = owner_query(
        cloned_database,
        "SELECT encode(token_hash, 'hex'), accepted_at IS NOT NULL FROM operator_invitations",
    )
    # The enrollment's token, hashed, has taken the place of the link's.
    assert accepted is True
    assert stored == (hash_token(answer.cookies[COOKIE]) or b"").hex()
    assert stored != (hash_token(invitation.token) or b"").hex()
    # A password is not enough: the operator is not active before the second factor.
    assert statuses(cloned_database) == ["invited"]


@pytest.mark.req("CASE-OPS-008")
def test_confirming_stores_the_encrypted_secret_and_the_hashes_and_activates_the_operator(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    post(api, ACCEPT, invitation.body())
    secret = enroll(api)

    answer = post(api, CONFIRM, code_of(secret))

    assert answer.status_code == 200
    ((factor_id, encrypted, key_id, step),) = owner_query(
        cloned_database,
        "SELECT id, encrypted_secret, key_id, last_accepted_step"
        " FROM operator_factors WHERE type = 'totp'",
    )
    stored = EncryptedTotpSecret(str(key_id), bytes(cast(bytes, encrypted)))
    assert decrypt_totp_secret([KEY], cast(uuid.UUID, factor_id), stored) == secret
    assert step is not None
    ((hashes,),) = owner_query(
        cloned_database,
        "SELECT recovery_code_hashes FROM operator_factors WHERE type = 'recovery_codes'",
    )
    shown = [hash_recovery_code(code) for code in answer.json()["recovery_codes"]]
    assert [bytes(code_hash) for code_hash in cast(list[bytes], hashes)] == shown
    assert owner_query(cloned_database, "SELECT status, version FROM operators") == [("active", 2)]


@pytest.mark.req("CASE-OPS-008")
def test_each_step_writes_its_audit_event_with_the_operator_as_actor_and_target(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    post(api, ACCEPT, invitation.body())
    post(api, CONFIRM, code_of(enroll(api)))

    ((operator_id,),) = owner_query(cloned_database, "SELECT id FROM operators")
    assert actions(cloned_database) == [
        "access.operator_invitation_accepted",
        "access.operator_enrolled",
    ]
    assert owner_query(
        cloned_database,
        "SELECT DISTINCT actor_type, actor_id, target_type, target_id, details::text"
        " FROM audit_events WHERE action LIKE 'access.%'",
    ) == [("operator", operator_id, "operator", operator_id, "{}")]


@pytest.mark.req("CASE-OPS-008")
def test_an_event_that_cannot_be_written_takes_its_step_back(
    api: TestClient,
    cloned_database: ClonedDatabase,
    invitation: Invitation,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class EventNotWrittenError(Exception):
        pass

    async def failing_record(*_arguments: object, **_options: object) -> None:
        raise EventNotWrittenError

    with monkeypatch.context() as patched:
        patched.setattr("app.platform.operators.enrollment.record_event", failing_record)
        with pytest.raises(EventNotWrittenError):
            post(api, ACCEPT, invitation.body())
    assert owner_query(cloned_database, "SELECT 1 FROM operator_credentials") == []

    # The invitation is still usable, and so is the authenticator after its own failure.
    assert post(api, ACCEPT, invitation.body()).status_code == 204
    secret = enroll(api)
    with monkeypatch.context() as patched:
        patched.setattr("app.platform.operators.enrollment.record_event", failing_record)
        with pytest.raises(EventNotWrittenError):
            post(api, CONFIRM, code_of(secret))
    assert statuses(cloned_database) == ["invited"]
    assert post(api, CONFIRM, code_of(secret)).status_code == 200


@pytest.mark.req("CASE-OPS-007")
@pytest.mark.req("BKO-R7")
def test_an_expired_or_revoked_invitation_is_refused_like_an_unknown_one(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    unknown = post(api, ACCEPT, Invitation("A" * 43, invitation.enrollment_code).body())
    wrong_code = post(api, ACCEPT, Invitation(invitation.token, "AAAA" * 6).body())
    owner_query(
        cloned_database, "UPDATE operator_invitations SET expires_at = now() - interval '1 second'"
    )
    expired = post(api, ACCEPT, invitation.body())
    owner_query(
        cloned_database,
        "UPDATE operator_invitations SET expires_at = now() + interval '1 day', revoked_at = now()",
    )
    revoked = post(api, ACCEPT, invitation.body())

    for refusal in (unknown, wrong_code, expired, revoked):
        assert refusal.status_code == 400
        assert refusal.json()["code"] == "invalid_invitation"
        assert "set-cookie" not in refusal.headers
    assert owner_query(cloned_database, "SELECT 1 FROM operator_credentials") == []


@pytest.mark.req("CASE-OPS-007")
def test_an_invitation_of_an_operator_who_is_no_longer_invited_is_refused(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    owner_query(cloned_database, "UPDATE operators SET status = 'suspended', suspended_at = now()")

    assert post(api, ACCEPT, invitation.body()).json()["code"] == "invalid_invitation"


@pytest.mark.req("CASE-OPS-007")
def test_an_enrollment_is_still_open_after_twenty_nine_minutes(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    post(api, ACCEPT, invitation.body())
    age_acceptance(cloned_database, "29 minutes")

    assert post(api, CONFIRM, code_of(enroll(api))).status_code == 200


@pytest.mark.req("CASE-OPS-007")
@pytest.mark.parametrize("path", [ENROLL, CONFIRM])
@pytest.mark.parametrize(
    ("change", "status"),
    [
        (
            "UPDATE operator_invitations SET accepted_at = now() - interval '30 minutes'",
            "invited",
        ),
        ("UPDATE operators SET status = 'suspended', suspended_at = now()", "suspended"),
    ],
    ids=["thirty minutes old", "operator suspended"],
)
def test_an_enrollment_that_is_over_enrolls_nothing(  # noqa: PLR0913 - two fixtures, three inputs
    api: TestClient,
    cloned_database: ClonedDatabase,
    invitation: Invitation,
    path: str,
    change: str,
    status: str,
) -> None:
    post(api, ACCEPT, invitation.body())
    code = code_of(enroll(api))
    owner_query(cloned_database, change)

    refusal = post(api, path, code if path == CONFIRM else None)

    assert refusal.status_code == 401
    assert refusal.json()["code"] == "operator_session_required"
    assert statuses(cloned_database) == [status]
    assert recovery_sets(cloned_database) == 0


@pytest.mark.req("CASE-OPS-008")
def test_a_confirmation_before_an_authenticator_is_a_wrong_code_and_changes_nothing(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    post(api, ACCEPT, invitation.body())

    refusal = post(api, CONFIRM, {"code": "000000"})

    assert refusal.status_code == 403
    assert refusal.json()["code"] == "incorrect_second_factor"
    assert statuses(cloned_database) == ["invited"]
    assert post(api, CONFIRM, code_of(enroll(api))).status_code == 200


@pytest.mark.req("CASE-OPS-007")
def test_the_links_token_is_not_the_token_of_an_enrollment(
    api: TestClient, invitation: Invitation
) -> None:
    api.cookies.set(COOKIE, invitation.token)

    assert post(api, ENROLL).status_code == 401


def both_at_once(send: Callable[[], httpx.Response]) -> list[int]:
    """The statuses of two requests that leave together, lowest first."""
    barrier = Barrier(2)

    def one(_: int) -> int:
        barrier.wait(timeout=10)
        return send().status_code

    with ThreadPoolExecutor(2) as threads:
        return sorted(threads.map(one, range(2)))


@pytest.mark.req("CASE-OPS-009")
@pytest.mark.req("BKO-R7")
def test_two_acceptances_at_once_give_one_enrollment(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    assert both_at_once(lambda: post(api, ACCEPT, invitation.body())) == [204, 400]
    assert actions(cloned_database) == ["access.operator_invitation_accepted"]


@pytest.mark.req("CASE-OPS-009")
def test_two_confirmations_at_once_show_one_set_of_recovery_codes(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    post(api, ACCEPT, invitation.body())
    code = code_of(enroll(api))
    # Sent by hand: the first answer clears the client's cookie, and both must carry it.
    cookie = {"Cookie": f"{COOKIE}={api.cookies[COOKIE]}"}
    api.cookies.clear()

    def confirm() -> httpx.Response:
        return cast(httpx.Response, api.post(CONFIRM, json=code, headers=cookie))

    assert both_at_once(confirm) == [200, 401]
    assert actions(cloned_database)[1:] == ["access.operator_enrolled"]
    assert recovery_sets(cloned_database) == 1


def test_asking_again_replaces_the_authenticator_that_was_not_confirmed(
    api: TestClient, cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    post(api, ACCEPT, invitation.body())
    first, second = enroll(api), enroll(api)

    assert first != second
    assert owner_query(cloned_database, "SELECT count(*) FROM operator_factors") == [(1,)]
    assert post(api, CONFIRM, code_of(second)).status_code == 200


def test_the_enrollment_is_read_from_a_cookie_split_in_two_headers(
    api: TestClient, invitation: Invitation
) -> None:
    post(api, ACCEPT, invitation.body())
    split = [("Cookie", "theme=dark"), ("Cookie", f"{COOKIE}={api.cookies[COOKIE]}")]
    api.cookies.clear()

    assert api.post(ENROLL, headers=[*CSRF_PROOF.items(), *split]).status_code == 200


def test_the_fixed_secret_of_development_and_tests_takes_the_place_of_a_random_one(
    cloned_database: ClonedDatabase, invitation: Invitation
) -> None:
    settings = settings_for(cloned_database, fixed_secret=FIXED_SECRET)
    with TestClient(create_backoffice_app(settings), headers=CSRF_PROOF) as api:
        post(api, ACCEPT, invitation.body())

        assert post(api, ENROLL).json()["secret"] == FIXED_SECRET


@pytest.mark.req("CASE-OPS-010")
def test_a_production_start_without_the_key_of_the_secrets_is_refused_naming_the_setting() -> None:
    application = create_backoffice_app(Settings(environment=Environment.PRODUCTION))

    with pytest.raises(StartupRefusedError, match="APP_OPERATOR_TOTP_KEY"), TestClient(application):
        pass
