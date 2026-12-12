"""The production entry point, without a process or a database (ADR-0080, ADR-0087)."""

import asyncio
import inspect
import signal

import pytest
import uvicorn
from pydantic import ValidationError

from app.core.config import Environment, Settings
from app.main import create_app
from app.serve import DrainingServer, build_config


def test_the_method_the_override_replaces_is_the_one_uvicorn_installs() -> None:
    """ADR-0087's build-time proof: the pinned uvicorn still installs `handle_exit`.

    The shutdown test on a real process is the gate; this fails first, and says why.
    """
    parameters = list(inspect.signature(uvicorn.Server.handle_exit).parameters)
    installer = inspect.getsource(uvicorn.Server.capture_signals)

    assert parameters == ["self", "sig", "frame"]
    assert "self.handle_exit" in installer
    assert signal.SIGTERM in uvicorn.server.HANDLED_SIGNALS


def test_the_server_overrides_only_the_signal_handler() -> None:
    added = {
        name
        for name, value in vars(DrainingServer).items()
        if callable(value) and not name.startswith("__")
    }

    assert "handle_exit" in added
    assert added <= {"handle_exit", "_stop_after_draining", "_stop"}


def test_the_configuration_comes_from_the_settings() -> None:
    settings = Settings(
        environment=Environment.TEST,
        host="0.0.0.0",  # noqa: S104 - what a container sets
        port=9000,
        trusted_proxy_addresses="10.0.0.1",
        keep_alive_timeout_seconds=3,
        shutdown_timeout_seconds=12,
    )

    config = build_config(create_app(settings), settings)

    assert (config.host, config.port) == ("0.0.0.0", 9000)  # noqa: S104
    assert config.forwarded_allow_ips == "10.0.0.1"
    assert config.timeout_keep_alive == 3
    assert config.timeout_graceful_shutdown == 12
    assert config.workers is None or config.workers == 1
    assert not config.reload


def test_a_signal_with_no_loop_sets_the_flag_and_stops_at_once() -> None:
    settings = Settings(environment=Environment.TEST)
    application = create_app(settings)
    flag = application.state.shutdown_flag
    server = DrainingServer(build_config(application, settings), flag, drain_seconds=5)

    # No loop runs here: the handler stops at once, which is the safe reading.
    server.handle_exit(signal.SIGTERM, None)

    assert flag.shutting_down
    assert server.should_exit


def test_the_drain_and_the_timeout_stay_below_the_platforms_grace_period() -> None:
    Settings(
        shutdown_drain_seconds=5, shutdown_timeout_seconds=15, platform_grace_period_seconds=30
    )

    with pytest.raises(ValidationError, match="GRACE_PERIOD"):
        Settings(
            shutdown_drain_seconds=15,
            shutdown_timeout_seconds=15,
            platform_grace_period_seconds=30,
        )


def test_with_a_loop_the_first_signal_waits_and_a_second_one_stops() -> None:
    settings = Settings(environment=Environment.TEST)
    application = create_app(settings)
    flag = application.state.shutdown_flag
    server = DrainingServer(build_config(application, settings), flag, drain_seconds=60)

    async def send_two_signals() -> tuple[bool, bool, bool]:
        server.handle_exit(signal.SIGTERM, None)
        await asyncio.sleep(0.05)  # the loop runs the scheduled wait
        after_first = (flag.shutting_down, server.should_exit)
        server.handle_exit(signal.SIGTERM, None)
        return (*after_first, server.should_exit)

    assert asyncio.run(send_two_signals()) == (True, False, True)
