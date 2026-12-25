//! Traces and metrics through OpenTelemetry, sent only to a configured endpoint (ADR-0050).
//!
//! The SDK and its exporters read their other variables themselves (`OTEL_EXPORTER_OTLP_HEADERS`,
//! `OTEL_BSP_*`, `OTEL_RESOURCE_ATTRIBUTES`), as `contract/settings.md` says.

use std::time::Duration;

use opentelemetry::metrics::{Meter, MeterProvider, NoopMeterProvider};
use opentelemetry::trace::{TraceContextExt, TracerProvider};
use opentelemetry::{Context, KeyValue};
use opentelemetry_otlp::{
    ExporterBuildError, MetricExporter, SpanExporter, WithExportConfig, WithHttpConfig,
};
use opentelemetry_sdk::Resource;
use opentelemetry_sdk::metrics::SdkMeterProvider;
use opentelemetry_sdk::trace::{Sampler, SdkTracerProvider};
use tracing::Subscriber;
use tracing::level_filters::LevelFilter;
use tracing_subscriber::Layer;
use tracing_subscriber::filter::filter_fn;
use tracing_subscriber::layer::SubscriberExt;
use tracing_subscriber::registry;
use tracing_subscriber::registry::LookupSpan;
use url::Url;

use crate::failure::Failure;
use crate::logs::{json_lines, write_to_stderr};
use crate::settings::{TelemetrySettings, TracesSampler};
use crate::variables::InvalidVariable;
use export_client::ExportClient;

mod export_client;

/// Only a span opened with this target is recorded: the spans of the libraries, and those of
/// `#[tracing::instrument]`, may hold values.
pub const SPAN_TARGET: &str = "app::spans";

const COMMON_ENDPOINT: &str = "OTEL_EXPORTER_OTLP_ENDPOINT";
const TRACES_ENDPOINT: &str = "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT";
const METRICS_ENDPOINT: &str = "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT";

/// What sends the metrics of the process. Keep it as long as the process runs: they stop with it.
/// The traces are held by the subscriber, which is never dropped.
#[derive(Debug)]
pub struct Telemetry {
    /// None without an endpoint: the SDK writes an error for an instrument that nothing reads.
    meter_provider: Option<SdkMeterProvider>,
}

impl Telemetry {
    /// What the instruments of the program are made with.
    #[must_use]
    pub fn meter(&self) -> Meter {
        match &self.meter_provider {
            Some(provider) => provider.meter("app"),
            None => NoopMeterProvider::new().meter("app"),
        }
    }
}

/// Starts the logs, the traces and the metrics of the process. Call it once, inside the runtime,
/// which then sends what is exported.
///
/// # Errors
///
/// An endpoint is not an address, no certificate of the machine can be read for one in https, or
/// the logs were already started.
pub fn start_telemetry(settings: &TelemetrySettings) -> Result<Telemetry, Failure> {
    let resource = Resource::builder()
        .with_service_name(settings.service_name.clone())
        .build();
    let mut tracer_provider = SdkTracerProvider::builder()
        .with_resource(resource.clone())
        .with_sampler(sampler(settings));
    if let Some(exporter) = span_exporter(settings)? {
        tracer_provider = tracer_provider.with_batch_exporter(exporter);
    }
    let meter_provider = metric_exporter(settings)?.map(|exporter| {
        SdkMeterProvider::builder()
            .with_resource(resource)
            .with_periodic_exporter(exporter)
            .build()
    });
    tracing::subscriber::set_global_default(
        registry()
            .with(json_lines(settings.log_level, write_to_stderr))
            .with(spans(&tracer_provider.build())),
    )?;
    Ok(Telemetry { meter_provider })
}

/// The layer that records the spans opened with `SPAN_TARGET`, with their fields and nothing
/// else. A log event is not put on them: its text is redacted in the logs only.
#[must_use]
pub fn spans<S>(provider: &SdkTracerProvider) -> impl Layer<S>
where
    S: Subscriber + for<'span> LookupSpan<'span>,
{
    tracing_opentelemetry::layer()
        .with_tracer(provider.tracer("app"))
        .with_location(false)
        .with_target(false)
        .with_threads(false)
        .with_tracked_inactivity(false)
        .with_filter(
            filter_fn(|metadata| metadata.is_span() && metadata.target() == SPAN_TARGET)
                .with_max_level_hint(LevelFilter::INFO),
        )
}

/// Puts an error or a panic on the open span: its type and its frames, never its message.
pub fn record_exception(kind: &str, stack: &str) {
    Context::map_current(|context| {
        context.span().add_event(
            "exception",
            vec![
                KeyValue::new("exception.type", kind.to_owned()),
                KeyValue::new("exception.stacktrace", stack.to_owned()),
            ],
        );
    });
}

/// None without an endpoint: an exporter made with none would send to `localhost`.
fn span_exporter(settings: &TelemetrySettings) -> Result<Option<SpanExporter>, Failure> {
    let Some(address) = traces_address(settings)? else {
        return Ok(None);
    };
    let exporter = SpanExporter::builder()
        .with_http()
        .with_http_client(ExportClient::for_address(&address)?)
        .with_endpoint(address.as_str())
        .build()
        .map_err(|refusal| without_its_text(&refusal, TRACES_ENDPOINT))?;
    Ok(Some(exporter))
}

/// None without an endpoint, as above.
fn metric_exporter(settings: &TelemetrySettings) -> Result<Option<MetricExporter>, Failure> {
    let Some(address) = metrics_address(settings)? else {
        return Ok(None);
    };
    let exporter = MetricExporter::builder()
        .with_http()
        .with_http_client(ExportClient::for_address(&address)?)
        .with_endpoint(address.as_str())
        .build()
        .map_err(|refusal| without_its_text(&refusal, METRICS_ENDPOINT))?;
    Ok(Some(exporter))
}

/// The refusal quotes the address, which may hold a password.
fn without_its_text(_: &ExporterBuildError, endpoint: &str) -> Failure {
    anyhow::anyhow!("the exporter of {endpoint} or {COMMON_ENDPOINT} refuses its OTEL_* variables")
        .into()
}

/// Where the traces go: none when no endpoint is set, and then nothing leaves the process.
fn traces_address(settings: &TelemetrySettings) -> Result<Option<Url>, InvalidVariable> {
    signal_address(
        settings,
        (TRACES_ENDPOINT, settings.traces_endpoint.as_deref()),
        "traces",
    )
}

fn metrics_address(settings: &TelemetrySettings) -> Result<Option<Url>, InvalidVariable> {
    signal_address(
        settings,
        (METRICS_ENDPOINT, settings.metrics_endpoint.as_deref()),
        "metrics",
    )
}

/// The endpoint of one signal is used as it is; the common one is completed with the signal's
/// path, as the OpenTelemetry specification has it.
fn signal_address(
    settings: &TelemetrySettings,
    (variable, own_endpoint): (&str, Option<&str>),
    signal: &str,
) -> Result<Option<Url>, InvalidVariable> {
    if let Some(endpoint) = own_endpoint {
        return http_address(variable, endpoint).map(Some);
    }
    let Some(endpoint) = &settings.endpoint else {
        return Ok(None);
    };
    let mut address = http_address(COMMON_ENDPOINT, endpoint)?;
    if let Ok(mut path) = address.path_segments_mut() {
        path.pop_if_empty().extend(["v1", signal]);
    }
    Ok(Some(address))
}

fn http_address(variable: &str, text: &str) -> Result<Url, InvalidVariable> {
    Url::parse(text)
        .ok()
        .filter(|address| matches!(address.scheme(), "http" | "https"))
        .ok_or_else(|| InvalidVariable::new(variable, "be an address in http or https"))
}

fn sampler(settings: &TelemetrySettings) -> Sampler {
    let ratio = Sampler::TraceIdRatioBased(settings.traces_sampler_ratio);
    match settings.traces_sampler {
        TracesSampler::AlwaysOn => Sampler::AlwaysOn,
        TracesSampler::AlwaysOff => Sampler::AlwaysOff,
        TracesSampler::TraceIdRatio => ratio,
        TracesSampler::ParentBasedAlwaysOn => Sampler::ParentBased(Box::new(Sampler::AlwaysOn)),
        TracesSampler::ParentBasedAlwaysOff => Sampler::ParentBased(Box::new(Sampler::AlwaysOff)),
        TracesSampler::ParentBasedTraceIdRatio => Sampler::ParentBased(Box::new(ratio)),
    }
}

/// How long one export may take, OpenTelemetry's default.
const EXPORT_TIMEOUT: Duration = Duration::from_secs(10);

#[cfg(test)]
mod tests;
