"""The ordered shutdown on a real process (ADR-0080 point 8, ADR-0087 rule 3).

Each test starts the application as its own process, on its own database, and sends it
`SIGTERM`. This is the gate of every uvicorn upgrade: the override of its signal handling
can break silently, and only a process that really receives the signal shows it.
"""

import contextlib
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
from database_server import ClonedDatabase

pytestmark = [pytest.mark.database, pytest.mark.real_commit]

DRAIN_SECONDS = 2.0
START_TIMEOUT_SECONDS = 30.0
EXIT_TIMEOUT_SECONDS = 20.0
# What the stop signal ends the process with: the exit code, or the signal re-raised once the
# shutdown is done.
CLEAN_EXITS = (0, -signal.SIGTERM)


@dataclass
class Observed:
    """What a client saw while the process was stopping."""

    probe_statuses: list[int] = field(default_factory=list)
    probe_refused: bool = False
    signal_sent_at: float = 0.0
    refused_at: float = 0.0
    busy_done_at: float = 0.0
    busy_status: int | None = None
    busy_body: str | None = None
    stream_ended: bool = False


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def running(
    command: list[str], database: ClonedDatabase, port: int, log: Path
) -> Iterator[subprocess.Popen[bytes]]:
    """Start the process with the settings of a deployment, and wait until it is ready."""
    environment = {
        "APP_ENVIRONMENT": "test",
        "APP_DATABASE_URL": database.application_url,
        "APP_HOST": "127.0.0.1",
        "APP_PORT": str(port),
        "APP_SHUTDOWN_DRAIN_SECONDS": str(DRAIN_SECONDS),
    }
    with log.open("wb") as output:
        process = subprocess.Popen(  # noqa: S603 - the command is built in this file
            command, env=environment, stdout=output, stderr=subprocess.STDOUT
        )
    try:
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            assert process.poll() is None, log.read_text()
            with contextlib.suppress(httpx.TransportError):
                if httpx.get(f"http://127.0.0.1:{port}/readyz", timeout=1.0).status_code == 200:
                    break
            time.sleep(0.1)
        else:
            pytest.fail(f"the process was not ready in time:\n{log.read_text()}")
        yield process
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()


def probe_until_refused(port: int, observed: Observed) -> None:
    """Ask `/readyz` on a new connection until the server refuses connections."""
    deadline = time.monotonic() + EXIT_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"http://127.0.0.1:{port}/readyz", timeout=1.0)
        except httpx.ConnectError:
            observed.probe_refused = True
            observed.refused_at = time.monotonic()
            return
        except httpx.TransportError:
            time.sleep(0.05)  # a slow answer is neither a status nor a refusal
            continue
        observed.probe_statuses.append(response.status_code)
        time.sleep(0.05)


def stop_while_serving(
    command: list[str], database: ClonedDatabase, tmp_path: Path, *, with_stream: bool
) -> Observed:
    """Open a busy request (and a stream), send `SIGTERM`, and record what the client saw."""
    port = free_port()
    observed = Observed()
    base = f"http://127.0.0.1:{port}"

    def busy_request() -> None:
        response = httpx.get(f"{base}/busy", timeout=EXIT_TIMEOUT_SECONDS)
        observed.busy_status = response.status_code
        observed.busy_body = response.text
        observed.busy_done_at = time.monotonic()

    def stream_request() -> None:
        with httpx.stream("GET", f"{base}/stream", timeout=EXIT_TIMEOUT_SECONDS) as response:
            for _ in response.iter_bytes():
                pass
        observed.stream_ended = True

    with running(command, database, port, tmp_path / "process.log") as process:
        clients = [threading.Thread(target=busy_request)]
        if with_stream:
            clients.append(threading.Thread(target=stream_request))
        for client in clients:
            client.start()
        time.sleep(0.5)  # both requests are in progress
        observed.signal_sent_at = time.monotonic()
        process.send_signal(signal.SIGTERM)
        probe_until_refused(port, observed)
        for client in clients:
            client.join(EXIT_TIMEOUT_SECONDS)
        try:
            exit_code = process.wait(EXIT_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            pytest.fail("the process did not stop after SIGTERM")
        assert exit_code in CLEAN_EXITS
    return observed


def entry_command(*arguments: str) -> list[str]:
    return [sys.executable, str(Path(__file__).parent.parent / "shutdown_entry.py"), *arguments]


def test_readiness_fails_before_connections_are_refused_and_requests_finish(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    observed = stop_while_serving(entry_command(), cloned_database, tmp_path, with_stream=True)

    assert 503 in observed.probe_statuses, "readiness never failed before the refusal"
    # Once it fails, it keeps failing until the connections are refused.
    first_failure = observed.probe_statuses.index(503)
    assert set(observed.probe_statuses[first_failure:]) == {503}
    assert observed.probe_refused
    # The draining delay was waited: the server kept accepting connections for its length.
    assert observed.refused_at - observed.signal_sent_at >= DRAIN_SECONDS - 0.3
    # The request was still in progress when connections were refused, and it finished.
    assert observed.busy_done_at > observed.refused_at
    assert observed.busy_status == 200
    assert observed.busy_body == "finished"
    assert observed.stream_ended


def test_the_same_test_with_uvicorns_own_server_refuses_without_failing_readiness_first(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    """The override removed: the server stops accepting at once and `/readyz` never says 503."""
    observed = stop_while_serving(
        entry_command("plain"), cloned_database, tmp_path, with_stream=False
    )

    assert 503 not in observed.probe_statuses
    assert observed.probe_refused


def test_the_production_entry_point_fails_readiness_and_stops_on_sigterm(
    cloned_database: ClonedDatabase, tmp_path: Path
) -> None:
    port = free_port()
    command = [sys.executable, "-m", "app.serve"]

    with running(command, cloned_database, port, tmp_path / "process.log") as process:
        process.send_signal(signal.SIGTERM)
        observed = Observed()
        probe_until_refused(port, observed)
        assert process.wait(EXIT_TIMEOUT_SECONDS) in CLEAN_EXITS

    assert 503 in observed.probe_statuses
    assert observed.probe_refused
