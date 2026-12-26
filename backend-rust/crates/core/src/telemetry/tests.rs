use opentelemetry::trace::{Status, TraceContextExt};
use opentelemetry_sdk::trace::{InMemorySpanExporter, SdkTracerProvider};
use tracing::subscriber::with_default;
use tracing_subscriber::layer::SubscriberExt;
use tracing_subscriber::registry;

use super::{
    SPAN_TARGET, metric_exporter, metrics_address, record_exception, sampler, span_exporter, spans,
    traces_address,
};
use crate::settings::{TelemetrySettings, settings_from};
use crate::variables::Variables;

fn settings(pairs: &[(&str, &str)]) -> TelemetrySettings {
    let variables: Variables = pairs
        .iter()
        .map(|(name, value)| ((*name).to_owned(), (*value).into()))
        .collect();
    settings_from(&variables).unwrap().telemetry
}

mod rust_r25 {
    use super::*;

    /// Where the traces and the metrics go.
    fn addresses(pairs: &[(&str, &str)]) -> [Option<String>; 2] {
        let settings = settings(pairs);
        [traces_address(&settings), metrics_address(&settings)]
            .map(|address| address.unwrap().map(|address| address.to_string()))
    }

    /// Whether an exporter exists for the traces and for the metrics. One that is made with no
    /// address sends to `localhost`.
    fn exporters(pairs: &[(&str, &str)]) -> [bool; 2] {
        let settings = settings(pairs);
        [
            span_exporter(&settings).unwrap().is_some(),
            metric_exporter(&settings).unwrap().is_some(),
        ]
    }

    #[tokio::test]
    async fn no_exporter_exists_without_an_endpoint() {
        assert_eq!(exporters(&[]), [false, false]);
        for (name, expected) in [
            ("OTEL_EXPORTER_OTLP_ENDPOINT", [true, true]),
            ("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", [true, false]),
            ("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", [false, true]),
        ] {
            for endpoint in ["http://collector:4318", "https://collector"] {
                assert_eq!(exporters(&[(name, endpoint)]), expected, "{name}");
            }
        }
    }

    #[test]
    fn the_common_endpoint_is_completed_with_the_path_of_each_signal() {
        for (endpoint, start) in [
            ("http://collector:4318", "http://collector:4318"),
            ("http://collector:4318/", "http://collector:4318"),
            ("https://collector/otlp", "https://collector/otlp"),
            ("https://collector/otlp/", "https://collector/otlp"),
        ] {
            assert_eq!(
                addresses(&[("OTEL_EXPORTER_OTLP_ENDPOINT", endpoint)]),
                [
                    Some(format!("{start}/v1/traces")),
                    Some(format!("{start}/v1/metrics"))
                ]
            );
        }
    }

    #[test]
    fn the_endpoint_of_one_signal_is_used_as_it_is_and_for_that_signal_only() {
        let traces = ("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://traces/in");
        let metrics = ("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", "http://metrics/in");
        let common = ("OTEL_EXPORTER_OTLP_ENDPOINT", "http://common");

        assert_eq!(addresses(&[traces]), [Some(traces.1.to_owned()), None]);
        assert_eq!(addresses(&[metrics]), [None, Some(metrics.1.to_owned())]);
        assert_eq!(
            addresses(&[common, traces]),
            [
                Some(traces.1.to_owned()),
                Some("http://common/v1/metrics".to_owned())
            ]
        );
    }

    #[test]
    fn an_endpoint_that_is_no_address_is_refused_without_its_value() {
        for name in [
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
        ] {
            for value in [
                "hunter2",
                "grpc://hunter2:4317",
                "hunter2:4318",
                "http://",
                "https:///hunter2",
                "http:hunter2:4318",
            ] {
                let settings = settings(&[(name, value)]);
                let refusal = traces_address(&settings)
                    .and_then(|_| metrics_address(&settings))
                    .unwrap_err();
                assert_eq!(
                    refusal.to_string(),
                    format!("{name} must be an address in http or https"),
                    "{value}"
                );
            }
        }
    }

    /// The client would send neither, and every export would be refused.
    #[test]
    fn an_endpoint_with_a_user_or_a_password_is_refused_without_its_value() {
        for name in [
            "OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
        ] {
            for user in ["someone:hunter2", "hunter2", ":hunter2"] {
                let address = format!("https://{user}@collector");
                let settings = settings(&[(name, &address)]);
                let refusal = traces_address(&settings)
                    .and_then(|_| metrics_address(&settings))
                    .unwrap_err()
                    .to_string();
                assert!(refusal.starts_with(name), "{refusal}");
                assert!(refusal.contains("OTEL_EXPORTER_OTLP_HEADERS"), "{refusal}");
                assert!(!refusal.contains("hunter2"), "{refusal}");
            }
        }
    }

    #[test]
    fn each_sampler_name_makes_its_sampler() {
        for (name, expected) in [
            ("always_on", "AlwaysOn"),
            ("always_off", "AlwaysOff"),
            ("traceidratio", "TraceIdRatioBased(0.5)"),
            ("parentbased_always_on", "ParentBased(AlwaysOn)"),
            ("parentbased_always_off", "ParentBased(AlwaysOff)"),
            (
                "parentbased_traceidratio",
                "ParentBased(TraceIdRatioBased(0.5))",
            ),
        ] {
            let sampler = sampler(&settings(&[
                ("OTEL_TRACES_SAMPLER", name),
                ("OTEL_TRACES_SAMPLER_ARG", "0.5"),
            ]));
            assert_eq!(format!("{sampler:?}"), expected);
        }
    }

    #[test]
    fn only_the_spans_with_the_target_are_recorded_and_no_event_is() {
        let exporter = InMemorySpanExporter::default();
        let provider = SdkTracerProvider::builder()
            .with_simple_exporter(exporter.clone())
            .build();

        with_default(registry().with(spans(&provider)), || {
            let ours = tracing::info_span!(target: SPAN_TARGET, "ours", item_count = 3);
            ours.in_scope(|| {
                assert!(opentelemetry::Context::current().has_active_span());
                tracing::error_span!("library", secret = "marker-7c1f").in_scope(|| {
                    tracing::error!(secret = "marker-7c1f", "an event");
                    record_exception("some::Error", "at a.rs:1:2");
                });
            });
        });

        let recorded = exporter.get_finished_spans().unwrap();
        assert_eq!(recorded.len(), 1, "{recorded:?}");
        let span = &recorded[0];
        assert_eq!(span.name, "ours");
        // Nothing the bridge adds by itself: a thread, a place, a duration.
        let attributes: Vec<_> = span
            .attributes
            .iter()
            .map(|attribute| (attribute.key.as_str(), attribute.value.to_string()))
            .collect();
        assert_eq!(attributes, [("item_count", "3".to_owned())]);
        assert_eq!(span.status, Status::Unset);
        assert_eq!(span.events.len(), 1);
        let exception = &span.events.events[0];
        assert_eq!(exception.name, "exception");
        let attributes: Vec<_> = exception
            .attributes
            .iter()
            .map(|attribute| (attribute.key.as_str(), attribute.value.to_string()))
            .collect();
        assert_eq!(
            attributes,
            [
                ("exception.type", "some::Error".to_owned()),
                ("exception.stacktrace", "at a.rs:1:2".to_owned())
            ]
        );
    }
}
