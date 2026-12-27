"""OpenTelemetry traces and metrics, started once per process and exported only on request.

ADR-0050. Importing the application starts nothing: `create_app` marks the application for
instrumentation, which uses the API's no-op providers, and the lifespan calls
`start_telemetry`, which installs the SDK's. Without an OTLP endpoint no exporter exists, so
nothing leaves the process; the standard `OTEL_*` variables configure the rest (endpoint,
headers), read by the SDK and the exporters; the sampler comes from the settings.

Spans never hold a secret: an incoming request's span records the route template and no
address or query; SQL statements carry placeholders, never bound values.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import assert_never, override

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import (
    ALWAYS_OFF,
    ALWAYS_ON,
    ParentBased,
    Sampler,
    TraceIdRatioBased,
)
from opentelemetry.trace import Span, Status
from opentelemetry.util.http import (
    OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SANITIZE_FIELDS,
    get_custom_headers,
)
from opentelemetry.util.types import AttributeValue
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.types import Scope

from app.core.config import Settings

# Two signals, so the longest wait at shutdown is twice this, inside the platform's grace
# period (ADR-0080) with the draining delay and the shutdown timeout.
FLUSH_TIMEOUT_MILLISECONDS = 2000

# The address received, and what identifies the caller: IP addresses are personal data.
SCRUBBED_SERVER_ATTRIBUTES = (
    "url.full",
    "http.url",
    "url.path",
    "http.target",
    "url.query",
    "client.address",
    "client.port",
    "net.peer.ip",
    "net.peer.port",
    "user_agent.original",
    "http.user_agent",
)

# The headers that hold a session's token (ADR-0050, ADR-0107), as the library reads them: patterns
# searched in a header's name, so `cookie` is `Set-Cookie` too.
CREDENTIAL_HEADERS = ("authorization", "cookie")


@dataclass(frozen=True)
class Telemetry:
    tracer_provider: TracerProvider
    meter_provider: MeterProvider


def exports_traces(settings: Settings) -> bool:
    return bool(settings.otel_exporter_otlp_endpoint or settings.otel_exporter_otlp_traces_endpoint)


def exports_metrics(settings: Settings) -> bool:
    return bool(
        settings.otel_exporter_otlp_endpoint or settings.otel_exporter_otlp_metrics_endpoint
    )


def build_sampler(settings: Settings) -> Sampler:
    """The sampler the settings name; the default records every trace."""
    ratio = settings.otel_traces_sampler_arg
    match settings.otel_traces_sampler:
        case "always_on":
            return ALWAYS_ON
        case "always_off":
            return ALWAYS_OFF
        case "traceidratio":
            return TraceIdRatioBased(ratio)
        case "parentbased_always_off":
            return ParentBased(ALWAYS_OFF)
        case "parentbased_traceidratio":
            return ParentBased(TraceIdRatioBased(ratio))
        case "parentbased_always_on":
            return ParentBased(ALWAYS_ON)
        case _ as unreachable:
            assert_never(unreachable)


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


class MessageScrubber(SpanProcessor):
    """Remove exception and error messages from a span before any exporter sees it.

    The instrumentations record the exception of a failed request and the database's error
    text on the span, and both can hold a submitted value (`Key (email)=(a@b.c) already
    exists`). ADR-0050 records the type and the stack trace, never the text. It must be the
    first processor of the provider: processors run in the order they were added, and the
    SDK has no public way to change a span once it has ended, so this one replaces the two
    fields in place.
    """

    @override
    def on_end(self, span: ReadableSpan) -> None:
        span._status = Status(span.status.status_code)  # noqa: SLF001
        span._events = [  # noqa: SLF001
            Event(event.name, _without_message(event.attributes), event.timestamp)
            for event in span.events
        ]


def _without_message(attributes: Mapping[str, AttributeValue] | None) -> dict[str, AttributeValue]:
    kept = {
        name: value for name, value in (attributes or {}).items() if name != "exception.message"
    }
    stacktrace = kept.get("exception.stacktrace")
    if isinstance(stacktrace, str):
        # Frames start with "Traceback" or an indent; the lines of the message do not.
        kept["exception.stacktrace"] = "\n".join(
            line for line in stacktrace.splitlines() if line.startswith(("Traceback", " "))
        )
    return kept


def build_tracer_provider(settings: Settings, resource: Resource) -> TracerProvider:
    """A tracer provider with the settings' sampler, the scrubber first, then the exporters."""
    tracer_provider = TracerProvider(resource=resource, sampler=build_sampler(settings))
    tracer_provider.add_span_processor(MessageScrubber())
    for processor in span_processors(settings):
        tracer_provider.add_span_processor(processor)
    return tracer_provider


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
    tracer_provider = build_tracer_provider(settings, resource)
    meter_provider = MeterProvider(resource=resource, metric_readers=metric_readers(settings))
    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(meter_provider)
    _started = Telemetry(tracer_provider, meter_provider)
    return _started


def flush_telemetry() -> None:
    """Send what is buffered, waiting at most `FLUSH_TIMEOUT_MILLISECONDS` for each signal.

    This is network I/O: call it from a thread. The providers stay installed, since the API
    cannot replace them; the SDK shuts them down when the process exits.
    """
    if _started is not None:
        _started.tracer_provider.force_flush(FLUSH_TIMEOUT_MILLISECONDS)
        _started.meter_provider.force_flush(FLUSH_TIMEOUT_MILLISECONDS)


def scrub_server_span(span: Span, scope: Scope) -> None:
    """Blank the attributes that hold the address received, query included.

    The FastAPI instrumentation sets the route template (`http.route`) and names the span
    after it once the route is known. The address received can hold identifiers or a query
    with a token (ADR-0050).
    """
    if not span.is_recording():
        return
    for name in SCRUBBED_SERVER_ATTRIBUTES:
        span.set_attribute(name, "")


def instrument_application(application: FastAPI) -> None:
    """Mark the application for tracing; spans go to whatever provider the process installs.

    The library records headers only when its own variables ask for it; the credentials are
    redacted even then. The operator's list of headers to redact is added to: the argument
    replaces the variable.
    """
    operators_fields = get_custom_headers(OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SANITIZE_FIELDS)
    FastAPIInstrumentor.instrument_app(
        application,
        server_request_hook=scrub_server_span,
        exclude_spans=["send", "receive"],
        http_capture_headers_sanitize_fields=[*CREDENTIAL_HEADERS, *operators_fields],
    )


def instrument_engine(engine: AsyncEngine) -> None:
    """One span per query, with the statement as written (placeholders, no values).

    The instrumentor is a singleton that ignores a second engine, so a previous one is
    removed first (an application started again in the same process, as the tests do).
    """
    instrumentor = SQLAlchemyInstrumentor()  # type: ignore[no-untyped-call]
    if instrumentor.is_instrumented_by_opentelemetry:
        instrumentor.uninstrument()
    instrumentor.instrument(engine=engine.sync_engine)
