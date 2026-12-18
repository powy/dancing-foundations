"""The `storage_check` command against the local disk and against storage that misbehaves (ADR-0057)."""

import asyncio
import datetime as dt
import json
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

from app.core.storage import FileStorage, LocalFileStorage
from app.storage_check import CheckReport, check_storage, render

NOW = dt.datetime(2026, 12, 18, tzinfo=dt.UTC)


def local(folder: Path) -> LocalFileStorage:
    return LocalFileStorage(
        folder, b"a-signing-secret-for-the-tests-only", "http://x/s/", lambda: NOW
    )


class CorruptingStorage(LocalFileStorage):
    """Reads back other bytes than were written."""

    def read(self, key: str) -> AsyncIterator[bytes]:
        async def wrong() -> AsyncIterator[bytes]:
            yield b"not what was written"

        return wrong()


class ForgetfulStorage(LocalFileStorage):
    """Says it deleted, and keeps the object."""

    async def delete(self, key: str) -> None:
        return None


def run(storage: FileStorage) -> CheckReport:
    return asyncio.run(check_storage(storage))


def test_a_working_storage_passes_every_step_and_leaves_nothing(tmp_path: Path) -> None:
    report = run(local(tmp_path))

    assert report.ok
    assert [step.name for step in report.steps] == [
        "write",
        "read",
        "copy",
        "list",
        "signed_url",
        "delete",
    ]
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


def test_a_storage_that_reads_other_bytes_fails_the_read_and_the_copy(tmp_path: Path) -> None:
    report = run(
        CorruptingStorage(
            tmp_path, b"a-signing-secret-for-the-tests-only", "http://x/s/", lambda: NOW
        )
    )

    failed = {step.name for step in report.steps if not step.ok}
    assert not report.ok
    assert failed == {"read", "copy"}
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


def test_a_storage_that_keeps_what_it_deleted_fails_the_delete_step(tmp_path: Path) -> None:
    report = run(
        ForgetfulStorage(
            tmp_path, b"a-signing-secret-for-the-tests-only", "http://x/s/", lambda: NOW
        )
    )

    assert [step.name for step in report.steps if not step.ok] == ["delete"]


def test_the_report_is_one_json_object_or_a_line_per_step(tmp_path: Path) -> None:
    report = run(local(tmp_path))

    document = json.loads(render(report, as_json=True))
    assert document["ok"] is True
    assert set(document["steps"][0]) == {"name", "ok", "detail"}
    assert render(report, as_json=False).splitlines()[-1] == "storage check passed"


def command(
    tmp_path: Path, *arguments: str, directory: Path | None
) -> subprocess.CompletedProcess[str]:
    import os  # noqa: PLC0415

    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_")}  # noqa: TID251
    if directory is not None:
        env["APP_STORAGE_DIRECTORY"] = str(directory)
        env["APP_STORAGE_SIGNING_SECRET"] = "a-signing-secret-for-the-tests-only"  # noqa: S105 - a test value
    return subprocess.run(  # noqa: S603 - this interpreter and this module
        [sys.executable, "-m", "app.storage_check", *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
        cwd=tmp_path,
    )


def test_the_command_passes_on_a_configured_folder_and_prints_json(tmp_path: Path) -> None:
    completed = command(tmp_path, "--json", directory=tmp_path / "files")

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["ok"] is True


def test_the_command_fails_with_one_line_when_no_storage_is_configured(tmp_path: Path) -> None:
    completed = command(tmp_path, directory=None)

    assert completed.returncode == 1
    assert completed.stdout.strip() == "no file storage is configured"


def test_the_command_refuses_a_wrong_argument_with_exit_code_2(tmp_path: Path) -> None:
    assert command(tmp_path, "--nope", directory=None).returncode == 2
