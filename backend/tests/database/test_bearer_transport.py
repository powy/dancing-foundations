"""What HTTP cannot see of the bearer transport: the logs, the spans, a repeated header (ADR-0107).

What a client can see is in `conformance/auth/bearer-transport.test.ts`.
"""

import logging

import pytest
from database_server import ClonedDatabase
from fastapi import Depends, FastAPI
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_bearer_sign_in import api_with, bearer_sign_in
from test_sign_in import create_account, new_address

from app.core.current_session import require_session

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

ACCOUNT = "/api/account"
FAILING = "/api/test/failing"
UNKNOWN_TOKEN = "A" * 43


def mount_failing_route(application: FastAPI) -> None:
    async def fail() -> None:
        message = "a failure of the test"
        raise RuntimeError(message)

    # It fails once the token has been read.
    application.get(FAILING, operation_id="test_failing", dependencies=[Depends(require_session)])(
        fail
    )


@pytest.mark.req("MOB-R12")
@pytest.mark.req("CASE-MOBILE-002")
def test_the_token_is_in_no_log_line_and_no_span(
    cloned_database: ClonedDatabase,
    spans: InMemorySpanExporter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    address = new_address()
    create_account(cloned_database, address)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        assert isinstance(api.app, FastAPI)
        mount_failing_route(api.app)
        token = bearer_sign_in(api, address).json()["token"]
        bearer = {"Authorization": f"Bearer {token}"}
        caplog.set_level(logging.DEBUG)
        caplog.clear()
        spans.clear()

        statuses = [
            api.get(ACCOUNT, headers=bearer).status_code,
            api.get(ACCOUNT, headers={"Authorization": f"Bearer {UNKNOWN_TOKEN}"}).status_code,
            api.get(ACCOUNT, headers={**bearer, "Cookie": "session=any"}).status_code,
        ]
        with pytest.raises(RuntimeError):
            api.get(FAILING, headers=bearer)

    assert statuses == [200, 401, 400]
    logged = caplog.text + "".join(repr(vars(record)) for record in caplog.records)
    recorded = "".join(span.to_json() for span in spans.get_finished_spans())
    assert "request refused" in logged
    assert ACCOUNT in recorded
    assert FAILING in recorded
    for value in (token, UNKNOWN_TOKEN):
        assert value not in logged
        assert value not in recorded


@pytest.mark.req("CASE-MOBILE-003")
def test_several_authorization_headers_are_no_session(cloned_database: ClonedDatabase) -> None:
    address = new_address()
    create_account(cloned_database, address)

    with api_with(cloned_database, bearer_sessions_enabled=True) as api:
        value = f"Bearer {bearer_sign_in(api, address).json()['token']}"
        once = api.get(ACCOUNT, headers=[("Authorization", value)])
        twice = api.get(ACCOUNT, headers=[("Authorization", value), ("Authorization", value)])

    assert (once.status_code, twice.status_code) == (200, 401)
