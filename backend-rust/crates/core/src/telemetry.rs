//! Traces and metrics through OpenTelemetry, sent only to a configured endpoint (ADR-0050).
//!
//! The SDK and its exporters read their other variables themselves (`OTEL_EXPORTER_OTLP_HEADERS`,
//! `OTEL_BSP_*`, `OTEL_RESOURCE_ATTRIBUTES`), as `contract/settings.md` says.

use std::env;

use opentelemetry::metrics::{Meter, MeterProvider, NoopMeterProvider};
use opentelemetry::trace::{TraceContextExt, TracerProvider};
use opentelemetry::{Context, KeyValue};
use opentelemetry_otlp::{
    MetricExporter, OTEL_EXPORTER_OTLP_METRICS_TIMEOUT, OTEL_EXPORTER_OTLP_TRACES_TIMEOUT,
    SpanExporter, WithExportConfig, WithHttpConfig,
};
use opentelemetry_sdk::Resource;
use opentelemetry_sdk::metrics::SdkMeterProvider;
use opentelemetry_sdk::trace::{Sampler, SdkTracerProvider};
use tracing::Subscriber;
use tracing::level_filters::LevelFilter;
use tracing::subscriber::with_default;
use tracing_subscriber::Layer;
use tracing_subscriber::filter::filter_fn;
use tracing_subscriber::layer::SubscriberExt;
use tracing_subscriber::registry;
use tracing_subscriber::registry::LookupSpan;
use url::Url;

use crate::failure::Failure;
use crate::logs::{json_lines, write_to_stderr};
use crate::settings::{TelemetrySettings, TracesSampler, parse_address};
use crate::variables::InvalidVariable;
use export_client::{ExportClient, request_timeout};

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
    // An exporter warns of the variables it ignores while it is made: the logs come first.
    let logs = registry().with(json_lines(settings.log_level, write_to_stderr));
    let (span_exporter, metric_exporter) = with_default(logs, || {
        Ok::<_, Failure>((span_exporter(settings)?, metric_exporter(settings)?))
    })?;
    let mut tracer_provider = SdkTracerProvider::builder()
        .with_resource(resource.clone())
        .with_sampler(sampler(settings));
    if let Some(exporter) = span_exporter {
        tracer_provider = tracer_provider.with_batch_exporter(exporter);
    }
    let meter_provider = metric_exporter.map(|exporter| {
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
    let timeout = request_timeout(OTEL_EXPORTER_OTLP_TRACES_TIMEOUT, from_environment);
    let exporter = SpanExporter::builder()
        .with_http()
        .with_http_client(ExportClient::for_address(&address, timeout)?)
        .with_endpoint(address.as_str())
        .with_timeout(timeout)
        .build()
        .map_err(|_| refused_exporter(TRACES_ENDPOINT))?;
    Ok(Some(exporter))
}

/// None without an endpoint, as above.
fn metric_exporter(settings: &TelemetrySettings) -> Result<Option<MetricExporter>, Failure> {
    let Some(address) = metrics_address(settings)? else {
        return Ok(None);
    };
    let timeout = request_timeout(OTEL_EXPORTER_OTLP_METRICS_TIMEOUT, from_environment);
    let exporter = MetricExporter::builder()
        .with_http()
        .with_http_client(ExportClient::for_address(&address, timeout)?)
        .with_endpoint(address.as_str())
        .with_timeout(timeout)
        .build()
        .map_err(|_| refused_exporter(METRICS_ENDPOINT))?;
    Ok(Some(exporter))
}

/// In place of the exporter's own refusal, which quotes the address.
fn refused_exporter(endpoint: &str) -> Failure {
    anyhow::anyhow!("the exporter of {endpoint} or {COMMON_ENDPOINT} refuses its OTEL_* variables")
        .into()
}

/// A variable of the SDK, which is no setting of the contract.
fn from_environment(variable: &str) -> Option<String> {
    env::var(variable).ok()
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
    let (_, address) = parse_address(text)
        .ok_or_else(|| InvalidVariable::new(variable, "be an address in http or https"))?;
    if !address.username().is_empty() || address.password().is_some() {
        // The client would not send them. No `:` after `password`: the logs would redact the rest.
        return Err(InvalidVariable::new(
            variable,
            "hold no user and no password, which OTEL_EXPORTER_OTLP_HEADERS carries",
        ));
    }
    Ok(address)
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

#[cfg(test)]
mod tests;
