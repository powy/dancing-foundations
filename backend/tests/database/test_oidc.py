"""Sign-in and re-authentication through an identity provider, on a real database and a real provider.

The provider is a mock OpenID Connect server run as a container (`mise run services:test`,
ADR-0017), which signs real tokens; its issuers are in `infra/oidc/config.json`, each answering one
scenario. Each test works on its own copy of the migrated database and drives the application's
routes: the browser's part is played by following the provider's redirect by hand.
What is read back is read as the owner role.
"""

import asyncio
import datetime as dt
import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase, TestServer
from fastapi.testclient import TestClient
from foundation_auth.tokens import issue_token
from pydantic import SecretStr

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.main import create_app
from app.platform.accounts.oidc.adapter import OidcAdapter, ProviderAnswer

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

PROVIDER = f"http://localhost:{TestServer().oidc_port}"
CLIENT = "dancing-client"
START_SIGN_IN = "/api/auth/oidc/sign-in"
START_REAUTHENTICATION = "/api/auth/oidc/reauthenticate"
CALLBACK = "/api/auth/oidc/callback"
START_LINK = "/api/auth/oidc/link"
COMPLETE_SIGN_UP = "/api/auth/oidc/sign-up/complete"
SIGN_IN_PAGE = "http://testserver/sign-in?error=oidc"
CHECK_EMAIL_PAGE = "http://testserver/sign-in?oidc=check-email"
LINKED_PAGE = "http://testserver/account/sign-in-methods?linked=oidc"
LINK_REFUSED_PAGE = "http://testserver/account/sign-in-methods?error=oidc-link"
LINK = re.compile(r"http://testserver/signup/provider#token=([A-Za-z0-9_-]{43})")
HOME_PAGE = "http://testserver/"
COOKIE = re.compile(r"^(?P<name>[A-Za-z0-9_-]+)=(?P<value>[A-Za-z0-9_-]+);")
# What `infra/oidc/config.json` has the provider claim for these issuers.
AUTH_TIME = 1000
ADA = "subject-ada"


def issuer_address(issuer_id: str) -> str:
    return issuer_id if issuer_id.startswith("http") else f"{PROVIDER}/{issuer_id}"


def new_address() -> str:
    return f"person-{uuid.uuid4().hex}@example.org"  # noqa: TID251 - a test's own unique address


@pytest.fixture(scope="module", autouse=True)
def provider_is_up() -> None:
    """Wait for the provider's discovery document: its image has no health check."""
    deadline = time.monotonic() + 30
    while True:
        try:
            if httpx.get(f"{issuer_address('main')}/.well-known/openid-configuration").is_success:
                return
        except httpx.TransportError:
            time.sleep(0.5)
        if time.monotonic() > deadline:
            pytest.fail(f"no identity provider at {PROVIDER}: run `mise run services:test`")


@pytest.fixture
def make_api(cloned_database: ClonedDatabase) -> Iterator[Callable[..., TestClient]]:
    """Applications on the test's database, each configured for the issuer it is asked for."""
    with ExitStack() as stack:

        def build(issuer_id: str = "main", **changes: object) -> TestClient:
            changes = {"enabled_flags": frozenset({"sign_up"}), **changes}
            settings = Settings(
                environment=Environment.TEST,
                database_url=SecretStr(cloned_database.application_url),
                argon2_memory_kib=64,
                argon2_time_cost=1,
                session_cookie_name="session",
                session_cookie_secure=False,
                public_url="http://testserver",
                oidc_issuer=issuer_address(issuer_id),
                oidc_client_id=CLIENT,
                oidc_client_secret=SecretStr("a-client-secret-for-the-tests"),
                **changes,  # type: ignore[arg-type]
            )
            client = TestClient(create_app(settings), headers=CSRF_PROOF, follow_redirects=False)
            return stack.enter_context(client)

        yield build


def create_account(
    database: ClonedDatabase,
    address: str,
    *,
    issuer: str | None = None,
    subject: str = ADA,
    status: str = "active",
) -> str:
    """An active account, with the sign-in method of `issuer` and `subject` when given."""
    account_id = str(uuid.uuid4())  # noqa: TID251 - a test's own identifier
    owner_query(
        database,
        f"INSERT INTO accounts (id, status, email, email_verified_at) VALUES"  # noqa: S608
        f" ('{account_id}', '{status}', '{address}', now())",
    )
    if issuer is not None:
        owner_query(
            database,
            f"INSERT INTO sign_in_methods (id, account_id, issuer, subject) VALUES"  # noqa: S608
            f" ('{uuid.uuid4()}', '{account_id}', '{issuer}', '{subject}')",  # noqa: TID251
        )
    return account_id


def count(database: ClonedDatabase, table: str, where: str = "true") -> int:
    ((total,),) = owner_query(database, f"SELECT count(*) FROM {table} WHERE {where}")  # noqa: S608
    return int(str(total))


def events(database: ClonedDatabase) -> list[tuple[object, ...]]:
    return owner_query(
        database,
        "SELECT action, actor_id::text, details::text FROM auth_events ORDER BY occurred_at",
    )


def start(api: TestClient, path: str = START_SIGN_IN, *, session_pair: str | None = None) -> str:
    response = api.post(
        path, headers=carrying(api, session_pair, binding=False) if session_pair else {}
    )
    assert response.status_code == httpx.codes.OK, response.text
    assert response.headers["cache-control"] == "no-store"
    return str(response.json()["authorization_url"])


def at_provider(authorization_url: str, **replace: str) -> str:
    """The browser goes to the provider, which sends it back: the path and query of the return."""
    parts = urlsplit(authorization_url)
    asked = {name: values[0] for name, values in parse_qs(parts.query).items()}
    asked.update(replace)
    address = f"{parts.scheme}://{parts.netloc}{parts.path}"
    response = httpx.get(address, params=asked, follow_redirects=False)
    if response.status_code == httpx.codes.OK and "prompt" in asked:
        # `prompt=login` makes the provider ask the person to log in: the login form is posted.
        response = httpx.post(
            address, params=asked, data={"username": "ada"}, follow_redirects=False
        )
    assert response.status_code == httpx.codes.FOUND, response.text
    returned = urlsplit(response.headers["location"])
    return f"{returned.path}?{returned.query}"


def sign_in_through_provider(api: TestClient) -> httpx.Response:
    response: httpx.Response = api.get(at_provider(start(api)))
    return response


def session_cookie(response: httpx.Response) -> str:
    """The `name=value` pair of the session cookie a response set."""
    sessions = [
        c
        for c in response.headers.get_list("set-cookie")
        if not c.startswith(("oidc=", "oidc-sign-up="))
    ]
    found = COOKIE.match(sessions[0])
    assert found is not None
    return f"{found.group('name')}={found.group('value')}"


def no_session_cookie(response: httpx.Response) -> bool:
    """Whether a response sets no cookie but the clearing of the binding one."""
    return all(
        c.startswith(("oidc=", "oidc-sign-up=")) for c in response.headers.get_list("set-cookie")
    )


def carrying(
    api: TestClient, session_pair: str | None = None, *, binding: bool = True
) -> dict[str, str]:
    """A `Cookie` header: the session a request carries, and the binding cookie the browser holds.

    The client's own jar holds the binding cookie the last start set; a test says which session
    the request carries, and may leave the binding out (another browser).
    """
    pairs = [] if session_pair is None else [session_pair]
    held = api.cookies.get("oidc")
    if binding and held is not None:
        pairs.append(f"oidc={held}")
    return {"Cookie": "; ".join(pairs)}


# --- The start ---------------------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-019")
def test_a_start_stores_the_exchange_and_sends_the_browser_to_the_provider(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()

    address = start(api)

    parts = urlsplit(address)
    asked = {name: values[0] for name, values in parse_qs(parts.query).items()}
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == f"{issuer_address('main')}/authorize"
    assert asked["response_mode"] == "query"
    assert asked["code_challenge_method"] == "S256"
    assert asked["scope"] == "openid email"
    assert asked["redirect_uri"] == "http://testserver/api/auth/oidc/callback"
    assert "prompt" not in asked
    ((purpose, state_hash_length, same_as_state, session_id, lifetime),) = owner_query(
        cloned_database,
        "SELECT purpose, octet_length(state_hash), nonce = '" + asked["nonce"] + "',"  # noqa: S608
        " session_id::text, (expires_at - created_at)::text FROM oidc_exchanges",
    )
    assert (purpose, state_hash_length, same_as_state, session_id) == ("sign_in", 32, True, None)
    assert lifetime == "00:10:00"
    # The state itself is never stored: not as the key and not in any other column.
    assert count(cloned_database, "oidc_exchanges", f"nonce = '{asked['state']}'") == 0


@pytest.mark.req("CASE-AUTH-019")
def test_each_start_has_its_own_state_nonce_and_verifier(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()

    first, second = start(api), start(api)

    def asked(address: str) -> dict[str, str]:
        return {n: v[0] for n, v in parse_qs(urlsplit(address).query).items()}

    for name in ("state", "nonce", "code_challenge"):
        assert asked(first)[name] != asked(second)[name]
    assert count(cloned_database, "oidc_exchanges") == 2


@pytest.mark.req("CASE-AUTH-019")
def test_a_reauthentication_starts_from_a_session_and_asks_for_a_new_sign_in(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    signed_in = sign_in_through_provider(api)
    assert signed_in.status_code == httpx.codes.FOUND

    address = start(api, START_REAUTHENTICATION)

    asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
    assert asked["prompt"] == "login"
    assert asked["max_age"] == "600"
    ((purpose, bound),) = owner_query(
        cloned_database,
        "SELECT purpose, session_id IS NOT NULL FROM oidc_exchanges WHERE purpose <> 'sign_in'",
    )
    assert (purpose, bound) == ("reauthenticate", True)


@pytest.mark.req("CASE-AUTH-019")
def test_a_reauthentication_cannot_start_without_a_session(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    response = make_api().post(START_REAUTHENTICATION)

    assert response.status_code == httpx.codes.UNAUTHORIZED
    assert response.json()["code"] == "unauthenticated"
    assert count(cloned_database, "oidc_exchanges") == 0


@pytest.mark.req("CASE-AUTH-019")
def test_a_provider_that_cannot_be_read_gives_503_and_stores_nothing(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    # Nothing listens at this address.
    api = make_api("http://localhost:1/main")

    response = api.post(START_SIGN_IN)

    assert response.status_code == httpx.codes.SERVICE_UNAVAILABLE
    assert response.json()["code"] == "service_unavailable"
    assert count(cloned_database, "oidc_exchanges") == 0


# --- The return of a sign-in --------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-021")
def test_a_known_subject_is_signed_in_with_a_session_cookie_that_works(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    address = new_address()
    account_id = create_account(cloned_database, address, issuer=issuer_address("main"))

    response = sign_in_through_provider(api)

    assert response.status_code == httpx.codes.FOUND
    assert response.headers["location"] == HOME_PAGE
    assert response.headers["cache-control"] == "no-store"
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 1
    assert events(cloned_database) == [
        ("auth.sign_in_succeeded", account_id, '{"method": "oidc"}'),
    ]
    account = api.get("/api/account", headers=carrying(api, session_cookie(response)))
    assert account.status_code == httpx.codes.OK
    assert account.json()["email"] == address
    assert count(cloned_database, "oidc_exchanges", "consumed_at IS NOT NULL") == 1


@pytest.mark.req("CASE-AUTH-021")
def test_the_session_a_request_carried_is_ended_when_the_sign_in_succeeds(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    first = sign_in_through_provider(api)

    second = api.get(at_provider(start(api)), headers=carrying(api, session_cookie(first)))

    assert second.status_code == httpx.codes.FOUND
    assert session_cookie(second) != session_cookie(first)
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 1
    assert api.get("/api/account", headers=carrying(api, session_cookie(first))).status_code == 401


@pytest.mark.req("CASE-AUTH-021")
def test_a_subject_no_account_holds_is_not_signed_in_and_no_account_is_created(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()

    response = sign_in_through_provider(api)

    assert response.status_code == httpx.codes.FOUND
    assert response.headers["location"] == CHECK_EMAIL_PAGE
    assert no_session_cookie(response)
    assert count(cloned_database, "accounts") == 0
    assert count(cloned_database, "sign_in_methods") == 0
    assert count(cloned_database, "sessions") == 0
    assert events(cloned_database) == [("auth.sign_in_failed", None, '{"method": "oidc"}')]


@pytest.mark.req("CASE-AUTH-021")
def test_a_provider_announcing_an_existing_address_never_attaches_to_that_account(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    # The provider says `ada@example.org` is verified, and an account has that address.
    api = make_api("announces-an-existing-address")
    account_id = create_account(cloned_database, "ada@example.org")
    methods_before = count(cloned_database, "sign_in_methods")

    response = sign_in_through_provider(api)

    # The same answer as for an address with no account; the owner is told by email.
    assert response.headers["location"] == CHECK_EMAIL_PAGE
    assert no_session_cookie(response)
    assert count(cloned_database, "sessions") == 0
    assert count(cloned_database, "sign_in_methods") == methods_before == 0
    assert count(cloned_database, "accounts") == 1
    assert count(cloned_database, "auth_tokens") == 0
    assert owner_query(
        cloned_database,
        f"SELECT email FROM accounts WHERE id = '{account_id}'",  # noqa: S608
    ) == [("ada@example.org",)]
    assert owner_query(cloned_database, "SELECT recipient, subject FROM email_outbox") == [
        ("ada@example.org", "You already have an account at Application")
    ]


@pytest.mark.req("CASE-AUTH-021")
@pytest.mark.parametrize("status", ["blocked", "being_deleted"])
def test_an_account_that_may_not_sign_in_is_not_signed_in(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase, status: str
) -> None:
    api = make_api()
    create_account(cloned_database, new_address(), issuer=issuer_address("main"), status=status)

    response = sign_in_through_provider(api)

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-021")
def test_the_subject_of_another_issuer_is_another_sign_in_method(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    # The same subject, held under a different issuer: no match (ADR-0070, issuer and subject).
    api = make_api()
    create_account(cloned_database, new_address(), issuer="https://other.example", subject=ADA)

    response = sign_in_through_provider(api)

    assert response.headers["location"] == CHECK_EMAIL_PAGE
    assert count(cloned_database, "sessions") == 0


# --- The binding of an exchange to its browser ---------------------------------------------------


@pytest.mark.req("CASE-AUTH-019")
def test_a_start_sets_a_binding_cookie_and_stores_only_its_hash(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()

    response = api.post(START_SIGN_IN)

    cookie = response.headers["set-cookie"]
    assert cookie.startswith("oidc=")
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    value = api.cookies.get("oidc")
    assert value is not None
    # The value itself is stored nowhere, whatever its encoding.
    assert count(cloned_database, "oidc_exchanges", f"'{value}' IN (nonce, code_verifier)") == 0
    assert count(cloned_database, "oidc_exchanges", "octet_length(browser_hash) = 32") == 1


@pytest.mark.req("CASE-AUTH-019")
@pytest.mark.parametrize("held", ["none", "another-browsers-cookie"])
def test_a_return_from_a_browser_that_did_not_start_the_exchange_signs_nobody_in(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase, held: str
) -> None:
    # Login CSRF: an attacker started the exchange and hands the return address to a victim.
    api = make_api()
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    returned = at_provider(start(api))
    victim = make_api()
    if held != "none":
        victim.cookies.set("oidc", issue_token().value)

    refused = victim.get(returned)

    assert refused.headers["location"] == SIGN_IN_PAGE
    assert "session=" not in "".join(refused.headers.get_list("set-cookie"))
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 0
    # The attacker's own browser is not harmed by the attempt: the exchange was not consumed.
    assert api.get(returned).headers["location"] == HOME_PAGE


@pytest.mark.req("CASE-AUTH-019")
def test_the_binding_cookie_is_cleared_by_the_return(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    create_account(cloned_database, new_address(), issuer=issuer_address("main"))

    response = sign_in_through_provider(api)

    cleared = [c for c in response.headers.get_list("set-cookie") if c.startswith("oidc=")]
    assert cleared
    assert "Max-Age=0" in cleared[0]


# --- The refusals --------------------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-020")
@pytest.mark.parametrize("issuer_id", ["wrong-audience", "wrong-issuer", "expired"])
def test_a_token_for_another_audience_from_another_issuer_or_expired_signs_nobody_in(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase, issuer_id: str
) -> None:
    api = make_api(issuer_id)
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address(issuer_id))

    response = sign_in_through_provider(api)

    assert response.headers["location"] == SIGN_IN_PAGE
    assert no_session_cookie(response)
    assert count(cloned_database, "sessions") == 0
    assert events(cloned_database) == [("auth.sign_in_failed", None, '{"method": "oidc"}')]
    assert count(cloned_database, "accounts", f"id = '{account_id}'") == 1


@pytest.mark.req("CASE-AUTH-020")
def test_a_token_with_another_nonce_signs_nobody_in(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    create_account(cloned_database, new_address(), issuer=issuer_address("main"))

    # The provider is told another nonce than the one the exchange stored.
    response = api.get(at_provider(start(api), nonce="a-nonce-the-exchange-never-made"))

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-020")
def test_a_token_whose_signature_was_tampered_with_signs_nobody_in(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = make_api()
    create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    original = OidcAdapter.answer_to

    async def tampered(self: OidcAdapter, code: str, code_verifier: str) -> ProviderAnswer:
        answer = await original(self, code, code_verifier)
        head, payload, signature = answer.id_token.split(".")
        flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
        return ProviderAnswer(id_token=f"{head}.{payload}.{flipped}", keys=answer.keys)

    monkeypatch.setattr(OidcAdapter, "answer_to", tampered)

    response = sign_in_through_provider(api)

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-019")
def test_a_return_with_the_wrong_state_is_refused_and_the_real_exchange_stays_usable(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    returned = at_provider(start(api))
    forged = re.sub(r"state=[^&]+", "state=" + issue_token().value, returned)

    refused = api.get(forged)
    accepted = api.get(returned)

    assert refused.headers["location"] == SIGN_IN_PAGE
    assert no_session_cookie(refused)
    assert accepted.headers["location"] == HOME_PAGE


@pytest.mark.req("CASE-AUTH-019")
@pytest.mark.parametrize(
    "query", ["", "?code=abc", "?state=", "?state=not-a-token&code=abc", f"?state={'a' * 65}"]
)
def test_a_return_with_no_state_or_one_that_is_not_ours_is_refused(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase, query: str
) -> None:
    response = make_api().get(CALLBACK + query)

    assert response.status_code == httpx.codes.FOUND
    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-019")
def test_a_return_that_is_replayed_finds_nothing(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    returned = at_provider(start(api))

    first = api.get(returned)
    replayed = api.get(returned)

    assert first.headers["location"] == HOME_PAGE
    assert replayed.headers["location"] == SIGN_IN_PAGE
    assert no_session_cookie(replayed)
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 1


@pytest.mark.req("CASE-AUTH-019")
def test_a_return_after_the_exchange_expired_is_refused(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = make_api()
    create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    returned = at_provider(start(api))
    later = utc_now() + dt.timedelta(minutes=11)
    monkeypatch.setattr("app.platform.accounts.oidc_routes.utc_now", lambda: later)

    response = api.get(returned)

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-019")
def test_a_person_who_denied_access_is_sent_back_and_the_exchange_is_spent(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api()
    started = urlsplit(start(api))
    state = parse_qs(started.query)["state"][0]

    response = api.get(f"{CALLBACK}?error=access_denied&state={state}")

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "oidc_exchanges", "consumed_at IS NOT NULL") == 1
    assert count(cloned_database, "sessions") == 0


# --- Re-authentication ---------------------------------------------------------------------------


def aged_session(database: ClonedDatabase, account_id: str) -> None:
    owner_query(
        database,
        "UPDATE sessions SET reauthenticated_at = now() - interval '1 hour'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )


def reauthenticated_at(database: ClonedDatabase, account_id: str) -> object:
    ((value,),) = owner_query(
        database,
        f"SELECT reauthenticated_at FROM sessions WHERE account_id = '{account_id}'",  # noqa: S608
    )
    return value


def at_the_provider_login_time(monkeypatch: pytest.MonkeyPatch) -> dt.datetime:
    """The provider's fixed `auth_time` is 1970: the application's clock is made to read just after
    it, in the module that reads the clock for these routes, so the login counts as just made."""
    login = dt.datetime.fromtimestamp(AUTH_TIME, dt.UTC) + dt.timedelta(seconds=5)
    monkeypatch.setattr("app.platform.accounts.oidc_routes.utc_now", lambda: login)
    return login


@pytest.mark.req("CASE-AUTH-022")
def test_a_new_sign_in_at_the_provider_makes_the_sessions_proof_recent(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = make_api()
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    cookie = session_cookie(sign_in_through_provider(api))
    other = create_account(
        cloned_database, new_address(), issuer=issuer_address("main"), subject="x"
    )
    aged_session(cloned_database, account_id)
    login = at_the_provider_login_time(monkeypatch)

    response = api.get(
        at_provider(start(api, START_REAUTHENTICATION)), headers=carrying(api, cookie)
    )

    assert response.status_code == httpx.codes.FOUND
    assert response.headers["location"] == HOME_PAGE
    assert reauthenticated_at(cloned_database, account_id) == login
    # Only that session: the other account has none, and the session itself is still valid.
    assert count(cloned_database, "sessions", f"account_id = '{other}'") == 0
    assert api.get("/api/account", headers=carrying(api, cookie)).status_code == httpx.codes.OK
    assert ("auth.reauthenticated", account_id, '{"method": "oidc"}') in events(cloned_database)


@pytest.mark.req("CASE-AUTH-022")
def test_an_authentication_time_older_than_the_maximum_age_does_not_count(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    # The provider claims `auth_time` 1970 and the clock is real: the login is decades old.
    api = make_api()
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    cookie = session_cookie(sign_in_through_provider(api))
    aged_session(cloned_database, account_id)
    before = reauthenticated_at(cloned_database, account_id)

    response = api.get(
        at_provider(start(api, START_REAUTHENTICATION)), headers=carrying(api, cookie)
    )

    assert response.headers["location"] == SIGN_IN_PAGE
    assert reauthenticated_at(cloned_database, account_id) == before
    assert ("auth.reauthentication_failed", None, '{"method": "oidc"}') in events(cloned_database)


@pytest.mark.req("CASE-AUTH-022")
def test_a_token_with_no_authentication_time_does_not_count(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
) -> None:
    # This provider returns no `auth_time`, as many do not: the proof fails closed.
    api = make_api("no-auth-time")
    account_id = create_account(
        cloned_database, new_address(), issuer=issuer_address("no-auth-time")
    )
    cookie = session_cookie(sign_in_through_provider(api))
    aged_session(cloned_database, account_id)
    before = reauthenticated_at(cloned_database, account_id)

    response = api.get(
        at_provider(start(api, START_REAUTHENTICATION)), headers=carrying(api, cookie)
    )

    assert response.headers["location"] == SIGN_IN_PAGE
    assert reauthenticated_at(cloned_database, account_id) == before


@pytest.mark.req("CASE-AUTH-022")
def test_a_return_for_another_subject_than_the_accounts_changes_nothing(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The session is of the account that holds `subject-ada` at this issuer; the person signs in
    # at the provider as `subject-grace` (another person, or the same one with another login).
    api = make_api("other-subject")
    account_id = create_account(
        cloned_database,
        new_address(),
        issuer=issuer_address("other-subject"),
        subject="subject-grace",
    )
    cookie = session_cookie(sign_in_through_provider(api))
    owner_query(
        cloned_database,
        f"UPDATE sign_in_methods SET subject = '{ADA}' WHERE account_id = '{account_id}'",  # noqa: S608
    )
    aged_session(cloned_database, account_id)
    before = reauthenticated_at(cloned_database, account_id)
    at_the_provider_login_time(monkeypatch)

    response = api.get(
        at_provider(start(api, START_REAUTHENTICATION)), headers=carrying(api, cookie)
    )

    assert response.headers["location"] == SIGN_IN_PAGE
    assert reauthenticated_at(cloned_database, account_id) == before
    assert ("auth.reauthentication_failed", account_id, '{"method": "oidc"}') in events(
        cloned_database
    )


@pytest.mark.req("CASE-AUTH-022")
def test_a_reauthentication_started_from_a_session_ended_since_changes_nothing(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = make_api()
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    cookie = session_cookie(sign_in_through_provider(api))
    returned = at_provider(start(api, START_REAUTHENTICATION))
    owner_query(cloned_database, f"DELETE FROM sessions WHERE account_id = '{account_id}'")  # noqa: S608
    at_the_provider_login_time(monkeypatch)

    response = api.get(returned, headers=carrying(api, cookie))

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sessions") == 0
    # The exchange went with the session it belonged to, so the return found nothing.
    assert count(cloned_database, "oidc_exchanges", "purpose = 'reauthenticate'") == 0


@pytest.mark.req("CASE-AUTH-022")
@pytest.mark.parametrize("carries", ["no session", "another session"])
def test_a_reauthentication_return_that_does_not_carry_the_session_it_started_from_changes_nothing(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
    carries: str,
) -> None:
    # Someone holding a session starts a re-authentication and has its owner sign in again.
    api = make_api()
    account_id = create_account(cloned_database, new_address(), issuer=issuer_address("main"))
    holder_session = session_cookie(sign_in_through_provider(api))
    # A real session of another account, at another issuer, in another browser.
    other_id = create_account(cloned_database, new_address(), issuer=issuer_address("no-auth-time"))
    other_session = session_cookie(sign_in_through_provider(make_api("no-auth-time")))
    aged_session(cloned_database, account_id)
    before = reauthenticated_at(cloned_database, account_id)
    returned = at_provider(start(api, START_REAUTHENTICATION, session_pair=holder_session))
    at_the_provider_login_time(monkeypatch)
    pair = None if carries == "no session" else other_session
    other_before = reauthenticated_at(cloned_database, other_id)

    response = api.get(returned, headers=carrying(api, pair))

    assert response.headers["location"] == SIGN_IN_PAGE
    assert reauthenticated_at(cloned_database, account_id) == before
    assert reauthenticated_at(cloned_database, other_id) == other_before


# --- Retention -----------------------------------------------------------------------------------


@pytest.mark.req("CASE-AUTH-019")
def test_the_purge_removes_the_exchanges_that_expired_over_a_day_ago_and_no_other(
    cloned_database: ClonedDatabase,
) -> None:
    from app.core.database import create_database_engine, create_session_factory  # noqa: PLC0415
    from app.platform.tasks.operations import purge_oidc_exchanges_in_batches  # noqa: PLC0415

    def row(age: str) -> str:
        return (
            "INSERT INTO oidc_exchanges (state_hash, purpose, nonce, code_verifier, browser_hash,"  # noqa: S608
            " created_at, expires_at) VALUES (sha256(gen_random_uuid()::text::bytea), 'sign_in', 'n', 'v',"
            " sha256('b'::bytea),"
            f" now() - interval '{age}' - interval '10 minutes', now() - interval '{age}')"
        )

    for age in ("25 hours", "23 hours", "1 minute"):
        owner_query(cloned_database, row(age))
    owner_query(
        cloned_database,
        "INSERT INTO oidc_exchanges (state_hash, purpose, nonce, code_verifier, browser_hash,"
        " created_at, expires_at) VALUES (sha256('live'::bytea), 'sign_in', 'n', 'v',"
        " sha256('b'::bytea), now(),"
        " now() + interval '10 minutes')",
    )

    async def purge() -> int:
        engine = create_database_engine(
            Settings(
                environment=Environment.TEST,
                database_url=SecretStr(cloned_database.application_url),
            )
        )
        try:
            return await purge_oidc_exchanges_in_batches(create_session_factory(engine))
        finally:
            await engine.dispose()

    assert asyncio.run(purge()) == 1
    assert count(cloned_database, "oidc_exchanges") == 3


# --- Sign-up of a person a provider announces ---------------------------------------------------


def link_of(database: ClonedDatabase, recipient: str) -> str:
    """The token of the link in the email that went to `recipient`."""
    ((body,),) = owner_query(
        database,
        f"SELECT text_body FROM email_outbox WHERE recipient = '{recipient}'",  # noqa: S608
    )
    found = LINK.search(str(body))
    assert found is not None, body
    return found.group(1)


def complete_sign_up(
    api: TestClient, token: str, browser: str | None = None, **changes: object
) -> httpx.Response:
    """Complete a sign-up; `browser` sends that value of the binding cookie explicitly, whatever
    the client's own cookies hold."""
    headers = {"Cookie": f"oidc-sign-up={browser}"} if browser is not None else {}
    response: httpx.Response = api.post(
        COMPLETE_SIGN_UP,
        json={"token": token, "terms_version": "1", **changes},
        headers=headers,
    )
    return response


@pytest.mark.req("CASE-AUTH-027")
def test_a_new_person_gets_one_email_and_no_account_before_the_link_is_used(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")

    response = sign_in_through_provider(api)

    assert response.headers["location"] == CHECK_EMAIL_PAGE
    assert no_session_cookie(response)
    assert count(cloned_database, "accounts") == 0
    assert count(cloned_database, "sign_in_methods") == 0
    assert owner_query(
        cloned_database,
        "SELECT purpose, account_id::text, email, issuer, subject FROM auth_tokens",
    ) == [
        (
            "oidc_sign_up",
            None,
            "new-person@example.org",
            issuer_address("new-person"),
            "subject-new",
        )
    ]
    assert owner_query(cloned_database, "SELECT recipient FROM email_outbox") == [
        ("new-person@example.org",)
    ]
    # A sign-in with the pending method signs nobody in.
    assert no_session_cookie(sign_in_through_provider(api))
    assert count(cloned_database, "accounts") == 0


@pytest.mark.req("CASE-AUTH-027")
def test_emails_to_one_address_are_limited_and_the_answer_does_not_change(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person", rate_limit_sign_up_email_max=1)

    first = sign_in_through_provider(api)
    second = sign_in_through_provider(api)

    assert first.headers["location"] == second.headers["location"] == CHECK_EMAIL_PAGE
    assert count(cloned_database, "auth_tokens") == 1
    assert count(cloned_database, "email_outbox") == 1


@pytest.mark.req("CASE-AUTH-027")
@pytest.mark.parametrize("issuer_id", ["unverified-address", "no-address", "malformed-address"])
def test_an_address_the_provider_does_not_say_is_verified_gets_nothing(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase, issuer_id: str
) -> None:
    api = make_api(issuer_id)

    response = sign_in_through_provider(api)

    assert response.headers["location"] == SIGN_IN_PAGE
    assert no_session_cookie(response)
    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0
    assert count(cloned_database, "accounts") == 0


@pytest.mark.req("CASE-AUTH-027")
def test_the_link_creates_the_account_with_the_providers_method_and_signs_the_person_in(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")

    created = complete_sign_up(api, token)

    assert created.status_code == httpx.codes.CREATED, created.text
    assert created.json()["email"] == "new-person@example.org"
    account_id = created.json()["account_id"]
    assert owner_query(
        cloned_database,
        "SELECT issuer, subject, account_id::text FROM sign_in_methods",
    ) == [(issuer_address("new-person"), "subject-new", account_id)]
    # No password, a personal organization, a profile and the terms.
    assert count(cloned_database, "credentials") == 0
    assert count(cloned_database, "organizations", "is_personal") == 1
    assert count(cloned_database, "profiles") == 1
    assert count(cloned_database, "sessions", f"account_id = '{account_id}'") == 1
    cookie = created.headers["set-cookie"].split(";")[0]
    assert api.get("/api/account", headers={"Cookie": cookie}).status_code == httpx.codes.OK
    assert ("auth.sign_up_completed", account_id, "{}") in events(cloned_database)
    # Later arrivals need no email: the subject is known.
    again = sign_in_through_provider(api)
    assert again.headers["location"] == HOME_PAGE
    assert count(cloned_database, "email_outbox") == 1


@pytest.mark.req("CASE-AUTH-027")
def test_a_link_used_in_another_browser_than_the_one_that_signed_in_creates_nothing(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")
    elsewhere = make_api("new-person")

    # Without a binding cookie, and with the binding of another browser.
    for other in (None, issue_token().value):
        refused = complete_sign_up(elsewhere, token, browser=other)
        assert refused.status_code == httpx.codes.BAD_REQUEST
        assert refused.json()["code"] == "invalid_link"
    assert count(cloned_database, "accounts") == 0
    # The link is not spent, and a refusal leaves the binding: the browser that signed in
    # can still use it.
    assert complete_sign_up(api, token).status_code == httpx.codes.CREATED


@pytest.mark.req("CASE-AUTH-027")
def test_an_expired_link_is_refused(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")
    owner_query(cloned_database, "UPDATE auth_tokens SET expires_at = now() - interval '1 minute'")

    assert complete_sign_up(api, token).status_code == httpx.codes.BAD_REQUEST
    assert count(cloned_database, "accounts") == 0


@pytest.mark.req("CASE-AUTH-027")
def test_a_link_is_used_once_and_a_wrong_one_is_refused(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")

    browser = api.cookies["oidc-sign-up"]

    assert complete_sign_up(api, token).status_code == httpx.codes.CREATED
    # The binding is sent again explicitly, so the refusals come from the link itself.
    replay = complete_sign_up(api, token, browser=browser)
    unknown = complete_sign_up(api, issue_token().value, browser=browser)

    assert replay.status_code == unknown.status_code == httpx.codes.BAD_REQUEST
    assert replay.json()["code"] == unknown.json()["code"] == "invalid_link"
    assert count(cloned_database, "accounts") == 1


@pytest.mark.req("CASE-AUTH-027")
def test_a_refused_link_leaves_the_binding_so_the_right_one_still_works(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")

    refused = complete_sign_up(api, issue_token().value)

    assert refused.status_code == httpx.codes.BAD_REQUEST
    assert not any(c.startswith("oidc-sign-up=") for c in refused.headers.get_list("set-cookie"))
    assert complete_sign_up(api, token).status_code == httpx.codes.CREATED


@pytest.mark.req("CASE-AUTH-027")
def test_the_terms_are_checked_before_the_link_is_used(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")

    refused = complete_sign_up(api, token, terms_version="0")

    assert refused.status_code == httpx.codes.UNPROCESSABLE_ENTITY
    assert count(cloned_database, "accounts") == 0
    assert count(cloned_database, "auth_tokens", "consumed_at IS NOT NULL") == 0
    assert complete_sign_up(api, token).status_code == httpx.codes.CREATED


@pytest.mark.req("CASE-AUTH-027")
def test_an_address_that_got_an_account_since_the_link_was_sent_creates_nothing(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")
    create_account(cloned_database, "new-person@example.org")

    refused = complete_sign_up(api, token)

    assert refused.status_code == httpx.codes.CONFLICT
    assert count(cloned_database, "accounts") == 1
    assert count(cloned_database, "sign_in_methods") == 0
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-027")
def test_a_method_another_account_holds_since_the_link_was_sent_creates_nothing(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person")
    sign_in_through_provider(api)
    token = link_of(cloned_database, "new-person@example.org")
    create_account(
        cloned_database, new_address(), issuer=issuer_address("new-person"), subject="subject-new"
    )

    refused = complete_sign_up(api, token)

    assert refused.status_code == httpx.codes.BAD_REQUEST
    assert count(cloned_database, "accounts") == 1
    assert count(cloned_database, "sessions") == 0


@pytest.mark.req("CASE-AUTH-027")
def test_with_sign_up_off_a_new_person_gets_no_email_and_the_completion_is_not_found(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    api = make_api("new-person", enabled_flags=frozenset())

    response = sign_in_through_provider(api)

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "auth_tokens") == 0
    assert count(cloned_database, "email_outbox") == 0
    assert complete_sign_up(api, issue_token().value).status_code == httpx.codes.NOT_FOUND


# --- Linking a provider to a signed-in account --------------------------------------------------


def signed_in_with_other_provider(
    make_api: Callable[..., TestClient], database: ClonedDatabase, address: str
) -> tuple[str, str]:
    """An account that holds the method of the provider `other-subject`, and its session."""
    account_id = create_account(
        database, address, issuer=issuer_address("other-subject"), subject="subject-grace"
    )
    cookie = session_cookie(sign_in_through_provider(make_api("other-subject")))
    return account_id, cookie


def made_proof_at_the_provider_login_time(database: ClonedDatabase, account_id: str) -> None:
    """The session's proof, as the clock of the callback (the provider's `auth_time`) sees it."""
    owner_query(
        database,
        f"UPDATE sessions SET reauthenticated_at = to_timestamp({AUTH_TIME}) WHERE account_id = '{account_id}'",  # noqa: S608, E501
    )


def link_through_provider(
    api: TestClient,
    cookie: str,
    database: ClonedDatabase,
    account_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> httpx.Response:
    at_the_provider_login_time(monkeypatch)
    address = start(api, START_LINK, session_pair=cookie)
    made_proof_at_the_provider_login_time(database, account_id)
    response: httpx.Response = api.get(at_provider(address), headers=carrying(api, cookie))
    return response


@pytest.mark.req("CASE-AUTH-028")
def test_a_signed_in_account_links_a_provider_after_a_recent_proof_and_a_new_sign_in(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    api = make_api("new-person")

    asked = api.post(START_LINK, headers=carrying(api, cookie, binding=False))
    assert asked.status_code == httpx.codes.OK
    assert "prompt=login" in asked.json()["authorization_url"]
    response = link_through_provider(api, cookie, cloned_database, account_id, monkeypatch)

    assert response.status_code == httpx.codes.FOUND
    assert response.headers["location"] == LINKED_PAGE
    assert owner_query(
        cloned_database,
        "SELECT issuer, subject FROM sign_in_methods"  # noqa: S608
        f" WHERE account_id = '{account_id}' ORDER BY issuer",
    ) == [
        (issuer_address("new-person"), "subject-new"),
        (issuer_address("other-subject"), "subject-grace"),
    ]
    assert ("auth.sign_in_method_linked", account_id, '{"method": "oidc"}') in events(
        cloned_database
    )
    # The linked provider now signs the account in.
    monkeypatch.undo()
    assert sign_in_through_provider(make_api("new-person")).headers["location"] == HOME_PAGE


@pytest.mark.req("CASE-AUTH-028")
def test_linking_cannot_start_without_a_session_or_with_an_old_proof(
    make_api: Callable[..., TestClient], cloned_database: ClonedDatabase
) -> None:
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    api = make_api("new-person")

    assert api.post(START_LINK).status_code == httpx.codes.UNAUTHORIZED
    aged_session(cloned_database, account_id)
    old = api.post(START_LINK, headers=carrying(api, cookie, binding=False))

    assert old.status_code == httpx.codes.FORBIDDEN
    assert old.json()["code"] == "reauthentication_required"
    assert count(cloned_database, "oidc_exchanges", "purpose = 'link'") == 0


@pytest.mark.req("CASE-AUTH-028")
def test_a_proof_that_went_stale_before_the_return_links_nothing(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    api = make_api("new-person")
    at_the_provider_login_time(monkeypatch)
    address = start(api, START_LINK, session_pair=cookie)
    # An hour older than the callback's clock (the provider's login time), not in its future.
    owner_query(
        cloned_database,
        f"UPDATE sessions SET reauthenticated_at = to_timestamp({AUTH_TIME}) - interval '1 hour'"  # noqa: S608
        f" WHERE account_id = '{account_id}'",
    )

    response = api.get(at_provider(address), headers=carrying(api, cookie))

    assert response.headers["location"] == LINK_REFUSED_PAGE
    assert count(cloned_database, "sign_in_methods") == 1
    assert ("auth.sign_in_method_link_failed", account_id, '{"method": "oidc"}') in events(
        cloned_database
    )


@pytest.mark.req("CASE-AUTH-028")
def test_an_identity_another_account_holds_is_refused_and_not_moved(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    holder = create_account(
        cloned_database, new_address(), issuer=issuer_address("new-person"), subject="subject-new"
    )
    api = make_api("new-person")

    response = link_through_provider(api, cookie, cloned_database, account_id, monkeypatch)

    assert response.headers["location"] == LINK_REFUSED_PAGE
    assert owner_query(
        cloned_database,
        f"SELECT account_id::text FROM sign_in_methods WHERE subject = 'subject-new'",  # noqa: S608, F541
    ) == [(holder,)]
    assert count(cloned_database, "sign_in_methods", f"account_id = '{account_id}'") == 1
    assert ("auth.sign_in_method_link_failed", account_id, '{"method": "oidc"}') in events(
        cloned_database
    )


@pytest.mark.req("CASE-AUTH-028")
def test_an_identity_the_same_account_already_holds_is_refused(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    api = make_api("other-subject")

    response = link_through_provider(api, cookie, cloned_database, account_id, monkeypatch)

    assert response.headers["location"] == LINK_REFUSED_PAGE
    assert count(cloned_database, "sign_in_methods", f"account_id = '{account_id}'") == 1


@pytest.mark.req("CASE-AUTH-028")
def test_a_provider_announcing_the_address_of_another_account_links_only_to_the_session(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The provider announces `new-person@example.org`, which another account has: nothing about
    # that address changes who the identity is attached to.
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    other = create_account(cloned_database, "new-person@example.org")
    api = make_api("new-person")

    response = link_through_provider(api, cookie, cloned_database, account_id, monkeypatch)

    assert response.headers["location"] == LINKED_PAGE
    assert count(cloned_database, "sign_in_methods", f"account_id = '{other}'") == 0
    assert count(cloned_database, "sign_in_methods", f"account_id = '{account_id}'") == 2


@pytest.mark.req("CASE-AUTH-028")
def test_a_link_return_that_does_not_carry_its_session_links_nothing(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    api = make_api("new-person")
    at_the_provider_login_time(monkeypatch)
    address = start(api, START_LINK, session_pair=cookie)
    made_proof_at_the_provider_login_time(cloned_database, account_id)

    response = api.get(at_provider(address), headers=carrying(api))

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sign_in_methods") == 1


@pytest.mark.req("CASE-AUTH-028")
def test_a_provider_that_gives_no_authentication_time_links_nothing(
    make_api: Callable[..., TestClient],
    cloned_database: ClonedDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account_id, cookie = signed_in_with_other_provider(make_api, cloned_database, new_address())
    api = make_api("no-auth-time")

    response = link_through_provider(api, cookie, cloned_database, account_id, monkeypatch)

    assert response.headers["location"] == SIGN_IN_PAGE
    assert count(cloned_database, "sign_in_methods") == 1
