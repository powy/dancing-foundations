"""Start the development stack the way a new contributor does, and see it answer.

`python -m repo_checks.clean_start` runs `mise run dev` (which waits for the services and
migrates first), waits until the API and the frontend each answer, then stops the stack. It
runs on a clean CI runner after `mise run setup`, so a step that works only on a machine that
has already been set up fails there. The API's and the frontend's addresses come from `API_PORT`
and `WEB_PORT`, as `.env.example` documents.
"""

import http.client
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_API_PORT = "8000"
DEFAULT_WEB_PORT = "5173"
# Services, migration, the API and the frontend's first compilation, from a cold cache.
TIMEOUT_SECONDS = 300
POLL_SECONDS = 1.0
REQUEST_TIMEOUT_SECONDS = 3
STOP_TIMEOUT_SECONDS = 30
DEV_COMMAND = ["mise", "run", "dev"]


@dataclass(frozen=True)
class Probe:
    """One address that must answer with a success status."""

    name: str
    url: str


def probes_for(environment: Mapping[str, str]) -> tuple[Probe, ...]:
    """Return what must answer: the API, its database, the frontend, and the frontend's route to the API."""
    api = f"http://127.0.0.1:{environment.get('API_PORT') or DEFAULT_API_PORT}"
    web = f"http://127.0.0.1:{environment.get('WEB_PORT') or DEFAULT_WEB_PORT}"
    return (
        Probe("API /healthz", f"{api}/healthz"),
        Probe("API /readyz", f"{api}/readyz"),
        Probe("frontend /", f"{web}/"),
        Probe("frontend /healthz, forwarded to the API", f"{web}/healthz"),
    )


def unanswered(probes: tuple[Probe, ...], status_of: Callable[[str], int | None]) -> list[Probe]:
    """Return the probes whose address does not answer `200` (`None`: no answer at all)."""
    return [probe for probe in probes if status_of(probe.url) != 200]


def wait_until_answering(
    probes: tuple[Probe, ...],
    status_of: Callable[[str], int | None],
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    is_running: Callable[[], bool],
) -> list[Probe]:
    """Poll until every probe answers, the stack stops, or the time is up; return what is missing."""
    deadline = clock() + TIMEOUT_SECONDS
    missing = unanswered(probes, status_of)
    while missing and is_running() and clock() < deadline:
        sleep(POLL_SECONDS)
        missing = unanswered(probes, status_of)
    return missing


def http_status(url: str) -> int | None:
    """Return the status a GET gets, or `None` when nothing answers yet."""
    address = urlsplit(url)
    connection = http.client.HTTPConnection(
        address.hostname or "127.0.0.1", address.port, timeout=REQUEST_TIMEOUT_SECONDS
    )
    try:
        connection.request("GET", address.path or "/")
        return connection.getresponse().status
    except OSError, http.client.HTTPException:
        return None
    finally:
        connection.close()


def report(probes: tuple[Probe, ...], missing: list[Probe]) -> str:
    """Say which probes answered and which did not."""
    lines = [
        f"{'FAIL' if probe in missing else 'ok  '} {probe.name}: {probe.url}" for probe in probes
    ]
    return "\n".join(lines)


def main(environment: Mapping[str, str]) -> int:
    """Run `mise run dev`, probe it, stop it; return the exit code."""
    probes = probes_for(environment)
    # A group of its own, so the stop signal reaches the API and the frontend, not only mise.
    stack = subprocess.Popen(DEV_COMMAND, start_new_session=True)  # noqa: S603
    try:
        missing = wait_until_answering(
            probes,
            http_status,
            clock=time.monotonic,
            sleep=time.sleep,
            is_running=lambda: stack.poll() is None,
        )
    finally:
        _stop(stack)
    sys.stdout.write(report(probes, missing) + "\n")
    if missing:
        sys.stderr.write("clean start: the stack did not answer everywhere.\n")
        return 1
    return 0


def _stop(stack: subprocess.Popen[bytes]) -> None:
    if stack.poll() is None:
        os.killpg(stack.pid, signal.SIGINT)
        try:
            stack.wait(timeout=STOP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            os.killpg(stack.pid, signal.SIGKILL)
            stack.wait()


if __name__ == "__main__":
    sys.exit(main(dict(os.environ)))  # noqa: TID251
