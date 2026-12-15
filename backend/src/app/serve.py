"""The production entry point: `python -m app.serve` (ADR-0087).

It starts uvicorn from the application's own code, as one process, so that on `SIGTERM` the
application acts before the server does (ADR-0080): `/readyz` fails and open streams are told
to close, the process waits the draining delay so the load balancer stops sending requests,
and only then does the server stop accepting connections and let requests in progress finish.
`fastapi run` and the `uvicorn` command cannot do this: they stop the server at once.
"""

import asyncio
from types import FrameType

import uvicorn
from fastapi import FastAPI
from uvicorn import Config

from app.core.config import Settings
from app.core.logs import configure_logging
from app.core.readiness import ShutdownFlag
from app.main import app


class DrainingServer(uvicorn.Server):
    """uvicorn's server, with the stop signal answered in ADR-0080's order.

    ADR-0087: uvicorn has no public way to take over the stop signal, so this subclass
    replaces `handle_exit`, the handler `Server.capture_signals` installs for `SIGINT` and
    `SIGTERM`. It is the only place that touches uvicorn's internals; a test checks the
    method against the pinned version, and the shutdown test on a real process gates every
    upgrade (ADR-0080, point 8).
    """

    def __init__(self, config: Config, shutdown_flag: ShutdownFlag, drain_seconds: float) -> None:
        super().__init__(config)
        self._shutdown_flag = shutdown_flag
        self._drain_seconds = drain_seconds
        self._draining = False

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        # A second signal while draining skips the wait; once stopping, uvicorn's own rule
        # applies (a second SIGINT forces the exit).
        if self._draining or self.should_exit:
            super().handle_exit(sig, frame)
            return
        self._draining = True
        self._shutdown_flag.begin()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No loop yet, so no request to wait for: stop at once.
            super().handle_exit(sig, frame)
            return
        # The handler runs between two instructions of the main thread: hand the wait to the
        # loop through its thread-safe call, never `call_later` directly.
        loop.call_soon_threadsafe(self._stop_after_draining, loop, sig, frame)

    def _stop_after_draining(
        self, loop: asyncio.AbstractEventLoop, sig: int, frame: FrameType | None
    ) -> None:
        loop.call_later(self._drain_seconds, self._stop, sig, frame)

    def _stop(self, sig: int, frame: FrameType | None) -> None:
        if not self.should_exit:
            super().handle_exit(sig, frame)


def build_config(application: FastAPI, settings: Settings) -> Config:
    """Return uvicorn's configuration: every timeout and address comes from the settings.

    No `workers`, no reload: one process per container (ADR-0087, ADR-0080).
    """
    return Config(
        app=application,
        host=settings.host,
        port=settings.port,
        ws="none",
        # The application configures its JSON logs. uvicorn's access line writes the address
        # received, query included, so `RequestContextMiddleware` writes the access line.
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_proxy_addresses,
        timeout_keep_alive=settings.keep_alive_timeout_seconds,
        timeout_graceful_shutdown=settings.shutdown_timeout_seconds,
    )


def serve(application: FastAPI) -> None:
    """Run the application until a stop signal has been answered; the process then ends."""
    settings: Settings = application.state.settings
    # Before uvicorn's first line, so the server's own messages are JSON too.
    configure_logging(settings.log_level)
    server = DrainingServer(
        build_config(application, settings),
        shutdown_flag=application.state.shutdown_flag,
        drain_seconds=settings.shutdown_drain_seconds,
    )
    server.run()


def main() -> None:
    serve(app)


if __name__ == "__main__":
    main()
