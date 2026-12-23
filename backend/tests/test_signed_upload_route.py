"""The signed upload address of the local disk, with no database (ADR-0058).

Its signature is checked with the signing secret, which development and tests set to a fixed,
published value. The address belongs to the local disk only: when the settings choose S3, a
direct upload goes to the bucket's own signed address, and this one must not write anything.
"""

import datetime as dt
import uuid

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.clock import utc_now
from app.core.config import Environment, Settings
from app.core.storage import S3FileStorage
from app.core.storage.local import sign
from app.main import create_app
from app.platform.files.api import create_storage
from app.platform.files.routes import STORAGE_PATH
from app.platform.files.transfers import staging_key_of


def test_the_local_signed_address_writes_nothing_when_the_storage_is_s3() -> None:
    settings = Settings(
        environment=Environment.TEST,
        storage_directory=None,  # `mise` sets the folder of development for every command
        # Nothing listens there: a write that reached the bucket would fail, not answer 404.
        storage_s3_bucket="files",
        storage_s3_endpoint="http://127.0.0.1:9",
        storage_s3_access_key_id="key-id",
        storage_s3_secret_access_key=SecretStr("a-secret-key"),
    )
    application = create_app(settings)
    application.state.storage = create_storage(settings)
    assert isinstance(application.state.storage, S3FileStorage)
    secret = settings.storage_signing_secret_bytes()
    assert secret is not None
    key = staging_key_of("item_attachment", f"org/{uuid.uuid7()}/{uuid.uuid7()}")
    expires_at = int((utc_now() + dt.timedelta(minutes=5)).timestamp())
    signature = sign(secret, key, "PUT", expires_at)

    sent = TestClient(application).put(
        f"{STORAGE_PATH}/{key}?method=PUT&expires={expires_at}&signature={signature}",
        content=b"%PDF-1.7\n",
    )

    assert sent.status_code == 404
