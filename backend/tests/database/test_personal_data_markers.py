"""Personal data stays out of the logs and the spans (ADR-0050, "Proof").

A unique marker is sent as the personal data of several requests: the address of an account in a
password reset, an address in an invitation, a name in an upload, and a wrong value in requests that fail
validation or sign-in. Every log line
and every span of the whole run is then searched for it. A control reads the marker back from
the database, so the search is known to look for something that did travel.
"""

import io
import json
import logging
from collections.abc import Iterator

import pytest
from csrf_proof import CSRF_PROOF
from database_access import owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import SecretStr
from test_audit_events import PASSPHRASE, create_account, new_id, sign_in, team_organization
from test_invitations import create_account as create_account_with_address

from app.core.config import Environment, Settings
from app.core.logs import configure_logging
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]


def new_marker() -> str:
    """A string no code of the application can produce by itself."""
    return f"marker{new_id()}"


@pytest.fixture
def api(
    cloned_database: ClonedDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[TestClient]:
    settings = Settings(
        environment=Environment.TEST,
        database_url=SecretStr(cloned_database.application_url),
        argon2_memory_kib=64,
        argon2_time_cost=1,
        session_cookie_name="session",
        session_cookie_secure=False,
        public_url="https://app.example.org",
        enabled_locales=("en", "fr"),
        storage_directory=tmp_path_factory.mktemp("storage"),
    )
    with TestClient(create_app(settings), headers=CSRF_PROOF) as client:
        yield client


@pytest.fixture
def log_output(api: TestClient) -> Iterator[io.StringIO]:
    """Every log line of the process, as the application writes it, once it is up."""
    stream = io.StringIO()
    levels = {name: logging.getLogger(name).level for name in ("", "httpx", "httpcore")}
    configure_logging("DEBUG", stream)
    yield stream
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)
    for handler in list(logging.getLogger().handlers):
        if handler.get_name() == "app-json":
            logging.getLogger().removeHandler(handler)


def everything_recorded(log_output: io.StringIO, spans: InMemorySpanExporter) -> str:
    """The text of every log line and of every span, with its attributes, events and status."""
    recorded_spans = [
        json.dumps(json.loads(span.to_json()), ensure_ascii=False)
        for span in spans.get_finished_spans()
    ]
    return log_output.getvalue() + "\n".join(recorded_spans)


def test_the_search_finds_a_marker_that_was_logged_and_one_that_was_traced(
    log_output: io.StringIO, spans: InMemorySpanExporter
) -> None:
    """The proof below is worth something only if its search can fail."""
    marker = new_marker()
    with trace.get_tracer("test").start_as_current_span("work") as span:
        span.set_attribute("subject", marker)
    assert marker in everything_recorded(log_output, spans)

    other = new_marker()
    logging.getLogger("app.test").info("hello", extra={"subject": other})
    assert other in everything_recorded(log_output, spans)


def test_a_marker_sent_through_several_requests_is_in_no_log_and_no_span(
    api: TestClient,
    cloned_database: ClonedDatabase,
    log_output: io.StringIO,
    spans: InMemorySpanExporter,
) -> None:
    marker = new_marker()
    owner_id, owner_address = create_account(cloned_database)
    organization_id = team_organization(cloned_database, [(owner_id, "owner")])
    _, member_address = create_account(cloned_database)
    reset_address = f"{marker}-reset@example.org"
    create_account_with_address(cloned_database, reset_address)
    invited_address = f"{marker}-invited@example.org"
    # The setup above wrote the marker in an SQL literal of its own: only the requests count.
    spans.clear()

    # A password reset for an account whose address holds the marker: it queues the email.
    assert api.post("/api/auth/password-reset", json={"email": reset_address}).status_code < 300
    # A failing validation: the marker is the submitted value that is wrong.
    assert (
        api.post("/api/auth/password-reset", json={"email": f"not an address {marker}"}).status_code
        == 422
    )
    assert (
        api.post(
            "/api/auth/sign-in", json={"email": member_address, "password": f"wrong {marker}"}
        ).status_code
        == 401
    )

    sign_in(api, owner_address)
    # An invitation, then a refused one whose role is the marker.
    invitation = api.post(
        f"/api/orgs/{organization_id}/invitations",
        json={"email": invited_address, "role": "member"},
    )
    assert invitation.status_code == 201
    refused = api.post(
        f"/api/orgs/{organization_id}/invitations", json={"email": invited_address, "role": marker}
    )
    assert refused.status_code == 422

    # An upload whose name holds the marker, in a type the policy refuses, then in one it accepts.
    for kind, status in (("text/html", 415), ("image/png", 201)):
        announced = api.post(
            f"/api/orgs/{organization_id}/files",
            json={
                "policy": "item_attachment",
                "name": f"{marker}.png",
                "size_bytes": 10,
                "type": kind,
            },
        )
        assert announced.status_code == status

    # Read before the control below, whose own query carries the marker in a span.
    recorded = everything_recorded(log_output, spans)
    assert len(spans.get_finished_spans()) > 0
    assert log_output.getvalue() != ""
    assert marker not in recorded
    assert PASSPHRASE not in recorded

    # The marker did travel: the invitation's email, waiting in the outbox, holds it.
    queued = owner_query(
        cloned_database,
        f"SELECT recipient FROM email_outbox WHERE recipient LIKE '%{marker}%'",  # noqa: S608
    )
    assert queued, "the invitation's marker never reached the outbox: the requests did not carry it"
    reset_mail = owner_query(
        cloned_database,
        f"SELECT recipient FROM email_outbox WHERE recipient = '{reset_address}'",  # noqa: S608
    )
    assert reset_mail, "no reset email for the marked account: the reset did not do its work"
    stored_names = owner_query(
        cloned_database,
        f"SELECT display_name FROM files WHERE display_name LIKE '%{marker}%'",  # noqa: S608
    )
    assert stored_names, "the marked file name was not stored: the upload did not do its work"
