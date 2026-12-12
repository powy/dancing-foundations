"""OpenTelemetry traces and metrics, started once per process and exported only on request.

ADR-0050. Importing the application starts nothing: `create_app` marks the application for
instrumentation, which uses the API's no-op providers, and the lifespan calls
`start_telemetry`, which installs the SDK's. Without an OTLP endpoint no exporter exists, so
nothing leaves the process; the standard `OTEL_*` variables configure the rest (endpoint,
headers, sampler), read by the SDK and the exporters.

Spans never hold a secret: an incoming request's span records the route template and no
address or query; SQL statements carry placeholders, never bound values.
"""

from dataclasses import dataclass

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.types import Scope

from app.core.config import Settings


@dataclass(frozen=True)
class Telemetry:
    tracer_provider: TracerProvider
    meter_provider: MeterProvider

    def shutdown(self) -> None:
        """Send what is buffered and stop the exporters' threads."""
        self.tracer_provider.shutdown()
        self.meter_provider.shutdown()


def exports_traces(settings: Settings) -> bool:
    return bool(settings.otel_exporter_otlp_endpoint or settings.otel_exporter_otlp_traces_endpoint)


def exports_metrics(settings: Settings) -> bool:
    return bool(
        settings.otel_exporter_otlp_endpoint or settings.otel_exporter_otlp_metrics_endpoint
    )


def span_processors(settings: Settings) -> tuple[SpanProcessor, ...]:
    """The processors that send spans out: none without an endpoint."""
    if not exports_traces(settings):
        return ()
    return (BatchSpanProcessor(OTLPSpanExporter()),)


def metric_readers(settings: Settings) -> tuple[MetricReader, ...]:
    """The readers that send metrics out: none without an endpoint."""
    if not exports_metrics(settings):
        return ()
    return (PeriodicExportingMetricReader(OTLPMetricExporter()),)


# The OpenTelemetry providers are global to the process and can be set once: a second start
# returns the first. The module state is that fact, not a cache.
_started: Telemetry | None = None


def start_telemetry(settings: Settings) -> Telemetry:
    """Install the SDK's providers, once per process; later calls return the first start.

    Tests read spans by adding an in-memory processor to the returned provider.
    """
    global _started  # noqa: PLW0603
    if _started is not None:
        return _started
    resource = Resource.create({"service.name": settings.otel_service_name})
    tracer_provider = TracerProvider(resource=resource)
    for processor in span_processors(settings):
        tracer_provider.add_span_processor(processor)
    meter_provider = MeterProvider(resource=resource, metric_readers=metric_readers(settings))
    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(meter_provider)
    _started = Telemetry(tracer_provider, meter_provider)
    return _started


def stop_telemetry() -> None:
    """Send what is buffered. The providers stay installed, since the API cannot replace them;
    the SDK shuts them down when the process exits."""
    if _started is not None:
        _started.tracer_provider.force_flush()
        _started.meter_provider.force_flush()


def scrub_server_span(span: Span, scope: Scope) -> None:
    """Replace the address of an incoming request by its host, and the span's name by the method.

    The route template is set on the span by the FastAPI instrumentation once the route is
    known. The address received can hold identifiers or a query with a token (ADR-0050).
    """
    if not span.is_recording():
        return
    for name in ("url.full", "http.url", "url.path", "http.target", "url.query"):
        span.set_attribute(name, "")


def instrument_application(application: FastAPI) -> None:
    """Mark the application for tracing; spans go to whatever provider the process installs."""
    FastAPIInstrumentor.instrument_app(
        application, server_request_hook=scrub_server_span, exclude_spans=["send", "receive"]
    )


def instrument_engine(engine: AsyncEngine) -> None:
    """One span per query, with the statement as written (placeholders, no values)."""
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)  # type: ignore[no-untyped-call]
