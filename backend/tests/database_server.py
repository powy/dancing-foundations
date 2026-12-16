"""The test server and the databases cloned from it (ADR-0031, ADR-0032)."""

from dataclasses import dataclass
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class TestServer(BaseSettings):
    """Where the test server is and who may do what on it.

    The values are those of `.env.example`, which the server is created with; a variable of
    the environment, such as a copy's own `.env` loaded by `mise`, wins.
    """

    __test__ = False  # Not a test class, whatever pytest thinks of the name.

    model_config = SettingsConfigDict(
        frozen=True,
        env_file=Path(__file__).resolve().parents[2] / ".env.example",
        extra="ignore",
    )

    # The development server, which the helpers must never touch.
    postgres_port: int
    postgres_db: str
    postgres_test_port: int
    postgres_test_db: str
    db_owner_user: str
    db_owner_password: str
    db_app_user: str
    db_app_password: str
    db_test_admin_user: str
    db_test_admin_password: str
    # Mailpit catches the emails (ADR-0020): `services:test` starts it beside the test database.
    mailpit_smtp_port: int
    mailpit_http_port: int
    # The mock identity provider of the OIDC tests (ADR-0017): `services:test` starts it too.
    oidc_port: int = 8180


@dataclass(frozen=True)
class ClonedDatabase:
    name: str
    owner_url: str
    application_url: str


def render_url(server: TestServer, user: str, password: str, database: str) -> str:
    url = URL.create(
        "postgresql+psycopg",
        username=user,
        password=password,
        host="127.0.0.1",
        port=server.postgres_test_port,
        database=database,
    )
    return url.render_as_string(hide_password=False)
