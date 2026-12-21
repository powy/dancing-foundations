"""Telemetry starts once, only when asked, and exports only to a configured endpoint (ADR-0050)."""

import subprocess
import sys
from pathlib import Path

import pytest
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.core.config import Environment, Settings
from app.core.telemetry import (
    exports_metrics,
    exports_traces,
    metric_readers,
    span_processors,
    start_telemetry,
)


def test_without_an_endpoint_no_exporter_exists() -> None:
    settings = Settings(environment=Environment.TEST)

    assert not exports_traces(settings)
    assert not exports_metrics(settings)
    assert span_processors(settings) == ()
    assert metric_readers(settings) == ()


def test_an_endpoint_creates_the_exporters() -> None:
    settings = Settings(
        environment=Environment.TEST, otel_exporter_otlp_endpoint="http://127.0.0.1:4318"
    )

    [processor] = span_processors(settings)
    try:
        assert isinstance(processor, BatchSpanProcessor)
        assert exports_metrics(settings)
    finally:
        processor.shutdown()  # type: ignore[no-untyped-call]


def test_a_signal_endpoint_exports_only_that_signal() -> None:
    settings = Settings(
        environment=Environment.TEST,
        otel_exporter_otlp_traces_endpoint="http://127.0.0.1:4318/v1/traces",
    )

    assert exports_traces(settings)
    assert not exports_metrics(settings)


def test_the_endpoint_is_read_from_the_standard_variable(monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "dancing-api")

    settings = Settings()

    assert settings.otel_exporter_otlp_endpoint == "http://collector:4318"
    assert settings.otel_service_name == "dancing-api"


def test_the_sdk_starts_once_per_process(span_exporter: object) -> None:
    first = start_telemetry(Settings(environment=Environment.TEST))
    second = start_telemetry(Settings(environment=Environment.TEST))

    assert first is second


def test_importing_the_application_installs_no_provider(backend_root: Path) -> None:
    code = (
        "from opentelemetry import trace, metrics; import app.main; "
        "print(type(trace.get_tracer_provider()).__name__, type(metrics.get_meter_provider()).__name__)"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=backend_root,
        env={"PATH": "/usr/bin:/bin"},
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.split() == ["ProxyTracerProvider", "_ProxyMeterProvider"]
