//! What is recorded of each request: its span, its duration and its access line (ADR-0050). None
//! holds what the caller sent: the address is the route's template, and a method that is not one
//! of HTTP's is `_OTHER`.

use axum::extract::{MatchedPath, Request, State};
use axum::http::{HeaderMap, Method};
use axum::middleware::Next;
use axum::response::Response;
use opentelemetry::KeyValue;
use opentelemetry::metrics::{Histogram, Meter};
use opentelemetry::propagation::{Extractor, TextMapPropagator};
use opentelemetry_sdk::propagation::TraceContextPropagator;
use tracing::field::Empty;
use tracing::{Instrument, Span};
use tracing_opentelemetry::OpenTelemetrySpanExt;

use crate::clock::monotonic_now;
use crate::request_id::current_request_id;
use crate::telemetry::SPAN_TARGET;

/// The limits, in seconds, that OpenTelemetry's conventions give for this measure.
const DURATION_LIMITS: [f64; 14] = [
    0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1.0, 2.5, 5.0, 7.5, 10.0,
];

/// What the access line says of a request no route took: a scanner's address is not recorded.
const UNMATCHED_ROUTE: &str = "unmatched";
const UNKNOWN_METHOD: &str = "_OTHER";
const TRACE_PARENT: &str = "traceparent";

/// The measures of the requests: their rate, their errors and their duration are in one.
#[derive(Clone, Debug)]
pub struct RequestMetrics {
    duration: Histogram<f64>,
}

impl RequestMetrics {
    #[must_use]
    pub fn new(meter: &Meter) -> Self {
        let duration = meter
            .f64_histogram("http.server.request.duration")
            .with_unit("s")
            .with_description("Duration of HTTP server requests.")
            .with_boundaries(DURATION_LIMITS.to_vec())
            .build();
        Self { duration }
    }
}

/// The middleware that records a request, until the head of its answer. It goes just inside
/// `identify_request`, and outside the layer that answers a panic. A request whose caller leaves
/// before the answer has a span, and neither a measure nor a line.
pub async fn record_request(
    State(metrics): State<RequestMetrics>,
    request: Request,
    next: Next,
) -> Response {
    let method = method_name(request.method());
    let route = request
        .extensions()
        .get::<MatchedPath>()
        .map(|path| path.as_str().to_owned());
    let span = request_span(method, route.as_deref());
    let caller = TraceContextPropagator::new().extract(&ParentOnly(request.headers()));
    // Refused only when no span is recorded, as in a test that records nothing.
    let _ = span.set_parent(caller);

    async move {
        let started = monotonic_now();
        let response = next.run(request).await;
        let seconds = started.elapsed().as_secs_f64();
        let status = response.status();

        let span = Span::current();
        span.record("http.response.status_code", i64::from(status.as_u16()));
        if status.is_server_error() {
            span.record("otel.status_code", "ERROR");
        }
        let mut attributes = vec![
            KeyValue::new("http.request.method", method),
            KeyValue::new("http.response.status_code", i64::from(status.as_u16())),
        ];
        attributes.extend(
            route
                .clone()
                .map(|route| KeyValue::new("http.route", route)),
        );
        metrics.duration.record(seconds, &attributes);
        tracing::info!(
            target: "app.access",
            method,
            route = route.as_deref().unwrap_or(UNMATCHED_ROUTE),
            status = status.as_u16(),
            duration_ms = rounded_milliseconds(seconds),
            "request"
        );
        response
    }
    .instrument(span)
    .await
}

/// The caller's `traceparent` and not its `tracestate`, a free text that the span would carry.
struct ParentOnly<'a>(&'a HeaderMap);

impl Extractor for ParentOnly<'_> {
    fn get(&self, key: &str) -> Option<&str> {
        (key == TRACE_PARENT)
            .then(|| self.0.get(key)?.to_str().ok())
            .flatten()
    }

    fn keys(&self) -> Vec<&str> {
        vec![TRACE_PARENT]
    }
}

fn request_span(method: &str, route: Option<&str>) -> Span {
    // The conventions of OpenTelemetry name the span of an unknown method `HTTP`.
    let verb = if method == UNKNOWN_METHOD {
        "HTTP"
    } else {
        method
    };
    let name = route.map_or_else(|| verb.to_owned(), |route| format!("{verb} {route}"));
    tracing::info_span!(
        target: SPAN_TARGET,
        "request",
        otel.name = name,
        otel.kind = "server",
        otel.status_code = Empty,
        app.request_id = current_request_id(),
        http.request.method = method,
        http.route = route,
        http.response.status_code = Empty,
    )
}

fn method_name(method: &Method) -> &'static str {
    match method.as_str() {
        "GET" => "GET",
        "HEAD" => "HEAD",
        "POST" => "POST",
        "PUT" => "PUT",
        "PATCH" => "PATCH",
        "DELETE" => "DELETE",
        "OPTIONS" => "OPTIONS",
        "CONNECT" => "CONNECT",
        "TRACE" => "TRACE",
        _ => UNKNOWN_METHOD,
    }
}

fn rounded_milliseconds(seconds: f64) -> f64 {
    (seconds * 1_000_000.0).round() / 1_000.0
}
