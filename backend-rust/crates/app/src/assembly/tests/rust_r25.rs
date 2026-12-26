//! What is recorded of a request: its span, its measures and its lines, with nothing it sent.

use std::panic::set_hook;
use std::sync::mpsc::channel;
use std::sync::{Arc, Mutex};

use app_core::database::measure_pool;
use app_core::logs::json_lines;
use app_core::settings::LogLevel;
use app_core::telemetry::spans;
use opentelemetry::KeyValue;
use opentelemetry::trace::{SpanKind, Status};
use opentelemetry_sdk::metrics::InMemoryMetricExporter;
use opentelemetry_sdk::metrics::data::{
    AggregatedMetrics, Metric, MetricData, ResourceMetrics, ScopeMetrics,
};
use opentelemetry_sdk::trace::{InMemorySpanExporter, SdkTracerProvider, SpanData};
use tracing_subscriber::layer::SubscriberExt;
use tracing_subscriber::registry;

use super::*;
use crate::panics;

const PARENT: &str = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01";

type Attributes = Vec<(String, String)>;

/// What a series of requests leaves behind.
struct Recorded {
    spans: Vec<SpanData>,
    lines: Vec<Value>,
    /// The attributes of each point of the duration, with its number of requests.
    durations: Vec<(Attributes, u64)>,
    /// All of it as text.
    text: String,
}

async fn record(requests: Vec<Request<Body>>) -> Recorded {
    let span_exporter = InMemorySpanExporter::default();
    let tracer_provider = SdkTracerProvider::builder()
        .with_simple_exporter(span_exporter.clone())
        .build();
    let metric_exporter = InMemoryMetricExporter::default();
    let meter_provider = SdkMeterProvider::builder()
        .with_periodic_exporter(metric_exporter.clone())
        .build();
    let log_text = Arc::new(Mutex::new(String::new()));
    let written = Arc::clone(&log_text);
    let logs = json_lines(LogLevel::Debug, move |line: &str| {
        written.lock().unwrap().push_str(line);
    });
    let state = AppState {
        request_metrics: RequestMetrics::new(&meter_provider.meter("test")),
        ..state_with(NO_DATABASE)
    };
    let router = assemble(routes_with_faults(), state);

    {
        let subscriber = registry().with(logs).with(spans(&tracer_provider));
        let _recording = tracing::subscriber::set_default(subscriber);
        for request in requests {
            answer(router.clone(), request).await;
        }
    }

    meter_provider.force_flush().unwrap();
    let spans = span_exporter.get_finished_spans().unwrap();
    let metrics = metric_exporter.get_finished_metrics().unwrap();
    let log_text = log_text.lock().unwrap().clone();
    Recorded {
        text: format!("{spans:?} {metrics:?} {log_text}"),
        lines: log_text
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect(),
        durations: durations_in(&metrics),
        spans,
    }
}

fn metrics_named<'a>(
    exported: &'a [ResourceMetrics],
    name: &'a str,
) -> impl Iterator<Item = &'a Metric> {
    exported
        .iter()
        .flat_map(ResourceMetrics::scope_metrics)
        .flat_map(ScopeMetrics::metrics)
        .filter(move |metric| metric.name() == name)
}

fn durations_in(exported: &[ResourceMetrics]) -> Vec<(Attributes, u64)> {
    metrics_named(exported, "http.server.request.duration")
        .flat_map(|metric| {
            assert_eq!(metric.unit(), "s");
            let AggregatedMetrics::F64(MetricData::Histogram(histogram)) = metric.data() else {
                panic!("{metric:?}");
            };
            histogram.data_points()
        })
        .map(|point| {
            // In seconds, most requests are far below the first limits of the SDK.
            let below_one_second = point.bounds().filter(|limit| *limit < 1.0).count();
            assert!(below_one_second >= 5, "{point:?}");
            (sorted(point.attributes()), point.count())
        })
        .collect()
}

fn sorted<'a>(attributes: impl IntoIterator<Item = &'a KeyValue>) -> Attributes {
    let mut attributes: Vec<_> = attributes
        .into_iter()
        .map(|attribute| (attribute.key.to_string(), attribute.value.to_string()))
        .collect();
    attributes.sort();
    attributes
}

fn attributes(expected: &[(&str, &str)]) -> Attributes {
    expected
        .iter()
        .map(|(name, value)| ((*name).to_owned(), (*value).to_owned()))
        .collect()
}

fn get_with(address: &str, headers: &[(&'static str, &str)]) -> Request<Body> {
    let mut request = get(address);
    for (name, value) in headers {
        request.headers_mut().insert(*name, value.parse().unwrap());
    }
    request
}

/// A method that is a valid word and none the application knows.
fn with_strange_method(address: &str) -> Request<Body> {
    let mut request = get(address);
    *request.method_mut() = MARKER.parse().unwrap();
    request
}

fn access_lines(recorded: &Recorded) -> Vec<&Value> {
    recorded
        .lines
        .iter()
        .filter(|line| line["logger"] == "app.access")
        .collect()
}

#[tokio::test]
async fn a_request_is_one_span_one_measure_and_one_line_with_the_same_identifiers() {
    let recorded = record(vec![get_with(
        "/healthz",
        &[("x-request-id", "caller-0001")],
    )])
    .await;

    assert_eq!(recorded.spans.len(), 1);
    let span = &recorded.spans[0];
    assert_eq!(span.name, "GET /healthz");
    assert_eq!(span.span_kind, SpanKind::Server);
    assert_eq!(span.status, Status::Unset);
    assert_eq!(
        sorted(&span.attributes),
        attributes(&[
            ("app.request_id", "caller-0001"),
            ("http.request.method", "GET"),
            ("http.response.status_code", "200"),
            ("http.route", "/healthz"),
        ])
    );
    let measured = attributes(&[
        ("http.request.method", "GET"),
        ("http.response.status_code", "200"),
        ("http.route", "/healthz"),
    ]);
    assert_eq!(recorded.durations, [(measured, 1)]);
    let lines = access_lines(&recorded);
    assert_eq!(lines.len(), 1);
    let line = lines[0];
    assert_eq!(line["level"], "INFO");
    assert_eq!(line["message"], "request");
    assert_eq!(line["method"], "GET");
    assert_eq!(line["route"], "/healthz");
    assert_eq!(line["status"], 200);
    assert!(line["duration_ms"].as_f64().unwrap() >= 0.0);
    assert_eq!(line["request_id"], "caller-0001");
    assert_eq!(line["trace_id"], span.span_context.trace_id().to_string());
    assert_eq!(line["span_id"], span.span_context.span_id().to_string());
}

#[tokio::test]
async fn an_address_no_route_takes_and_an_unknown_method_are_recorded_as_such() {
    let recorded = record(vec![get("/nowhere"), with_strange_method("/healthz")]).await;

    let names: Vec<_> = recorded.spans.iter().map(|span| &span.name[..]).collect();
    assert_eq!(names, ["GET", "HTTP /healthz"]);
    assert_eq!(recorded.spans[0].status, Status::Unset);
    assert!(
        sorted(&recorded.spans[1].attributes)
            .contains(&("http.request.method".to_owned(), "_OTHER".to_owned()))
    );
    let unmatched = sorted(&recorded.spans[0].attributes);
    assert!(
        unmatched.iter().all(|(name, _)| name != "http.route"),
        "{unmatched:?}"
    );
    let lines = access_lines(&recorded);
    assert_eq!(lines[0]["route"], "unmatched");
    assert_eq!(lines[0]["status"], 404);
    assert_eq!(lines[1]["method"], "_OTHER");
    assert_eq!(lines[1]["status"], 405);
}

#[tokio::test]
async fn a_request_continues_the_trace_of_its_caller() {
    let not_recorded = PARENT.replace("-01", "-00");
    let recorded = record(vec![
        get_with("/healthz", &[("traceparent", PARENT)]),
        get_with("/healthz", &[("traceparent", "not-a-trace")]),
        get_with("/healthz", &[("traceparent", &not_recorded)]),
    ])
    .await;

    let trace = "0af7651916cd43dd8448eb211c80319c";
    // The caller recorded nothing of the third: neither does the process.
    assert_eq!(recorded.spans.len(), 2);
    let continued = &recorded.spans[0];
    assert_eq!(continued.span_context.trace_id().to_string(), trace);
    assert_eq!(continued.parent_span_id.to_string(), "b7ad6b7169203331");
    let started = &recorded.spans[1];
    assert_ne!(started.span_context.trace_id().to_string(), trace);
    assert_eq!(access_lines(&recorded)[2]["trace_id"], trace);
}

/// `tracestate` is free text, which a span would carry to the provider.
#[tokio::test]
async fn the_state_that_a_caller_adds_to_its_trace_is_not_recorded() {
    let state = format!("vendor={MARKER}");
    let headers = [("traceparent", PARENT), ("tracestate", state.as_str())];

    let recorded = record(vec![get_with("/healthz", &headers)]).await;

    assert_eq!(
        recorded.spans[0].parent_span_id.to_string(),
        "b7ad6b7169203331"
    );
    assert!(!recorded.text.contains(MARKER), "{}", recorded.text);
}

#[tokio::test]
async fn a_failure_is_on_the_span_and_in_the_lines_by_its_type_and_its_place() {
    let recorded = record(vec![get("/fails")]).await;

    let span = &recorded.spans[0];
    assert_eq!(span.status, Status::error(""));
    let line = recorded
        .lines
        .iter()
        .find(|line| line["level"] == "ERROR")
        .unwrap();
    assert_eq!(line["message"], "the request failed");
    assert_eq!(line["trace_id"], span.span_context.trace_id().to_string());
    assert_eq!(line["exception"]["type"], "core::io::error::Error");
    let stack = line["exception"]["stack"].as_str().unwrap();
    assert!(
        stack.starts_with("at crates/app/src/assembly/tests.rs:"),
        "{stack}"
    );
    assert_eq!(span.events.len(), 1);
    assert_eq!(
        sorted(&span.events.events[0].attributes),
        attributes(&[
            ("exception.stacktrace", stack),
            ("exception.type", "core::io::error::Error"),
        ])
    );
}

#[tokio::test]
async fn a_panic_leaves_a_failed_span_and_an_access_line() {
    let (sender, reports) = channel();
    set_hook(Box::new(move |panic| {
        sender.send(panics::report(panic)).unwrap();
    }));

    let recorded = record(vec![get_with(
        "/panics",
        &[("x-request-id", "caller-0001")],
    )])
    .await;

    let span = &recorded.spans[0];
    assert_eq!(span.status, Status::error(""));
    // The hook writes the one line of the panic.
    assert_eq!(recorded.lines.len(), 1, "{:?}", recorded.lines);
    assert_eq!(access_lines(&recorded)[0]["status"], 500);
    let text = reports.recv().unwrap();
    let line: Value = serde_json::from_str(&text).unwrap();
    assert_eq!(line["request_id"], "caller-0001");
    assert_eq!(line["trace_id"], span.span_context.trace_id().to_string());
    assert_eq!(line["span_id"], span.span_context.span_id().to_string());
    let stack = line["exception"]["stack"].as_str().unwrap();
    assert!(
        stack.starts_with("at crates/app/src/assembly/tests.rs:"),
        "{stack}"
    );
    assert_eq!(span.events.len(), 1);
    assert_eq!(
        sorted(&span.events.events[0].attributes),
        attributes(&[("exception.stacktrace", stack), ("exception.type", "panic")])
    );
    assert!(!recorded.text.contains(MARKER) && !text.contains(MARKER));
}

#[tokio::test]
async fn nothing_a_caller_sends_or_an_error_says_is_recorded() {
    // Spaces: neither a valid identifier nor the name of a field.
    let sent = format!("{MARKER} sent");
    let encoded = sent.replace(' ', "%20");
    let headers = [
        "x-request-id",
        "traceparent",
        "user-agent",
        "cookie",
        "authorization",
        "x-forwarded-for",
    ]
    .map(|name| (name, sent.as_str()));
    let addresses = [
        format!("/{encoded}"),
        format!("/healthz?{encoded}={encoded}"),
        format!("/healthz?unknown={encoded}"),
        "/readyz".to_owned(),
        "/fails".to_owned(),
        "/panics".to_owned(),
    ];
    let mut requests = vec![with_strange_method("/healthz")];
    requests.extend(addresses.iter().map(|address| {
        let mut request = get_with(address, &headers);
        *request.body_mut() = Body::from(sent.clone());
        request
    }));

    let recorded = record(requests).await;

    assert_eq!(recorded.spans.len(), 7);
    assert_eq!(access_lines(&recorded).len(), 7);
    assert!(!recorded.text.contains(MARKER), "{}", recorded.text);
}

#[tokio::test]
async fn the_connections_of_the_pool_are_measured_by_state() {
    let exporter = InMemoryMetricExporter::default();
    let provider = SdkMeterProvider::builder()
        .with_periodic_exporter(exporter.clone())
        .build();
    let pool = state_with(&test_database()).database;
    measure_pool(&provider.meter("test"), &pool);
    let _used = pool.acquire().await.unwrap();

    provider.force_flush().unwrap();

    let metrics = exporter.get_finished_metrics().unwrap();
    let metric = metrics_named(&metrics, "db.client.connection.count")
        .next()
        .unwrap();
    let AggregatedMetrics::I64(MetricData::Sum(sum)) = metric.data() else {
        panic!("{metric:?}");
    };
    let mut points: Vec<_> = sum
        .data_points()
        .map(|point| (sorted(point.attributes()), point.value()))
        .collect();
    points.sort();
    let in_state = |state| {
        attributes(&[
            ("db.client.connection.pool.name", "app"),
            ("db.client.connection.state", state),
        ])
    };
    assert_eq!(points, [(in_state("idle"), 0), (in_state("used"), 1)]);
}
