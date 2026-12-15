"""A commit that fails gives the client an error, never a `200` (ADR-0083, ADR-0091 rule 3).

A deferred constraint is checked by the database at the commit, after the route wrote: the
last moment a business write can fail. The error is a failure, raised and answered once at the
edge as a generic `500`; the row is not there, and nothing of the database's message is sent.
"""

import pytest
import sqlalchemy as sa
from csrf_proof import CSRF_PROOF
from database_access import business_session, owner_query
from database_server import ClonedDatabase
from fastapi.testclient import TestClient

from app.core.config import Environment, Settings
from app.main import create_app

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

DUPLICATE_LABEL = "label-that-the-client-sent-twice"


@pytest.mark.req("CASE-TXN-001")
def test_a_commit_the_database_refuses_is_an_error_response_and_leaves_nothing(
    cloned_database: ClonedDatabase,
) -> None:
    owner_query(
        cloned_database,
        "CREATE TABLE commit_probe (label text UNIQUE DEFERRABLE INITIALLY DEFERRED)",
    )
    role = sa.make_url(cloned_database.application_url).username
    owner_query(cloned_database, f"GRANT SELECT, INSERT ON commit_probe TO {role}")
    application = create_app(Settings(environment=Environment.TEST))

    @application.post("/api/probe", operation_id="write_the_probe")
    async def write_the_probe() -> dict[str, str]:
        async with business_session(cloned_database) as session:
            for _ in range(2):
                await session.execute(
                    sa.text("INSERT INTO commit_probe VALUES (:label)"), {"label": DUPLICATE_LABEL}
                )
            await session.commit()
        return {"status": "saved"}

    response = TestClient(application, raise_server_exceptions=False, headers=CSRF_PROOF).post(
        "/api/probe"
    )

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["code"] == "internal_error"
    assert body["request_id"] == response.headers["x-request-id"]
    assert "commit_probe" not in response.text
    assert DUPLICATE_LABEL not in response.text
    assert owner_query(cloned_database, "SELECT count(*) FROM commit_probe") == [(0,)]
