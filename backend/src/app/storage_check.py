"""The storage check command: `python -m app.storage_check` (ADR-0057, CTR-R21).

It proves that the configured storage works as the application needs it, with one small object
under the prefix `check/`: it writes it, reads it back, copies it, lists it, asks for a signed
address and deletes both objects, then checks they are gone. Run it after configuring a bucket
and before the first deployment, and again when an access key changes. It touches no row and no
other object, and removes what it wrote even when a step fails.

Exit code 0 when every step passed, 1 when one failed or no storage is configured, 2 on a wrong
argument. `--json` prints one object: `{"ok", "steps": [{"name", "ok", "detail"}]}`.
"""

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import logging
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass
from functools import partial

from app.core.config import load_settings
from app.core.logs import configure_logging
from app.core.storage import FileStorage
from app.platform.files.api import create_storage

logger = logging.getLogger(__name__)

CHECK_PREFIX = "check/"
SIGNED_URL_LIFETIME = dt.timedelta(minutes=1)
FAILED_EXIT_CODE = 1


@dataclass(frozen=True)
class Step:
    """One thing the check tried, and what happened."""

    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class CheckReport:
    steps: tuple[Step, ...]

    @property
    def ok(self) -> bool:
        return bool(self.steps) and all(step.ok for step in self.steps)


async def _stream(content: bytes) -> AsyncIterator[bytes]:
    yield content


async def _read_all(storage: FileStorage, key: str) -> bytes:
    return b"".join([chunk async for chunk in storage.read(key)])


async def _attempt(name: str, action: Callable[[], Awaitable[str]]) -> Step:
    """Run one step; any failure of storage is the step's result, never a crash of the command."""
    try:
        return Step(name, True, await action())
    except Exception as error:  # noqa: BLE001 - a check reports every failure of the storage
        return Step(name, False, f"{type(error).__name__}: {error}")


@dataclass(frozen=True)
class Probe:
    """The two keys and the content one check uses."""

    key: str
    copy_key: str
    content: bytes

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


async def _write(storage: FileStorage, probe: Probe) -> str:
    stored = await storage.write(probe.key, _stream(probe.content))
    if stored.size_bytes != len(probe.content) or stored.content_hash != probe.digest:
        raise ValueError("the size or the hash it reports is not the content's")
    return f"{stored.size_bytes} bytes"


async def _read(storage: FileStorage, probe: Probe) -> str:
    if await _read_all(storage, probe.key) != probe.content:
        raise ValueError("the bytes read are not the bytes written")
    return "same bytes"


async def _copy(storage: FileStorage, probe: Probe) -> str:
    await storage.copy(probe.key, probe.copy_key)
    if await _read_all(storage, probe.copy_key) != probe.content:
        raise ValueError("the copy is not the source")
    return "copied"


async def _list(storage: FileStorage, probe: Probe) -> str:
    keys = {stored.key async for stored in storage.list_prefix(CHECK_PREFIX)}
    if not {probe.key, probe.copy_key} <= keys:
        raise ValueError("a written object is not listed")
    return "listed"


async def _signed(storage: FileStorage, probe: Probe) -> str:
    for method in ("GET", "PUT"):
        if not await storage.signed_url(probe.key, method, SIGNED_URL_LIFETIME):
            raise ValueError(f"no signed address for {method}")
    return "GET and PUT"


async def _delete(storage: FileStorage, probe: Probe) -> str:
    errors: list[Exception] = []
    for key in (
        probe.key,
        probe.copy_key,
        probe.key,
    ):  # deleting an absent object is no error (ADR-0059)
        try:
            await storage.delete(key)
        except Exception as error:  # noqa: BLE001 - every key is tried, the first failure is raised
            errors.append(error)
    if errors:
        raise errors[0]
    if await storage.exists(probe.key) or await storage.exists(probe.copy_key):
        raise ValueError("an object is still there after its deletion")
    return "deleted"


STEPS: tuple[tuple[str, Callable[[FileStorage, Probe], Awaitable[str]]], ...] = (
    ("write", _write),
    ("read", _read),
    ("copy", _copy),
    ("list", _list),
    ("signed_url", _signed),
    ("delete", _delete),
)


async def check_storage(storage: FileStorage) -> CheckReport:
    """Run the steps in order; the last one removes what the others wrote, whatever happened."""
    suffix = uuid.uuid7()
    probe = Probe(
        f"{CHECK_PREFIX}{suffix}",
        f"{CHECK_PREFIX}{suffix}.copy",
        f"storage check {suffix}".encode(),
    )
    steps = [await _attempt(name, partial(step, storage, probe)) for name, step in STEPS]
    return CheckReport(tuple(steps))


def render(report: CheckReport, *, as_json: bool) -> str:
    """The report as one JSON object, or one line per step for a person."""
    if as_json:
        return json.dumps({"ok": report.ok, "steps": [asdict(step) for step in report.steps]})
    lines = [f"{'ok  ' if step.ok else 'FAIL'} {step.name}: {step.detail}" for step in report.steps]
    return "\n".join([*lines, "storage check passed" if report.ok else "storage check FAILED"])


def parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="storage_check", description="Check the configured file storage with one small object."
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    return parser.parse_args(argv)


async def run(*, as_json: bool) -> int:
    settings = load_settings()
    configure_logging(settings.log_level)
    storage = create_storage(settings)
    if storage is None:
        message = "no file storage is configured"
        print(  # noqa: T201 - the command's output
            json.dumps({"ok": False, "steps": [], "error": message}) if as_json else message
        )
        return FAILED_EXIT_CODE
    report = await check_storage(storage)
    print(render(report, as_json=as_json))  # noqa: T201 - the command's output
    return 0 if report.ok else FAILED_EXIT_CODE


def main(argv: Sequence[str] | None = None) -> None:
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    sys.exit(asyncio.run(run(as_json=arguments.json)))


if __name__ == "__main__":
    main()
