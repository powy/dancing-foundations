use std::collections::BTreeSet;
use std::fs;
use std::sync::{Arc, Mutex};
use std::time::UNIX_EPOCH;

use opentelemetry::trace::TraceContextExt;
use opentelemetry_sdk::trace::SdkTracerProvider;
use serde_json::{Value, json};
use tracing::subscriber::with_default;
use tracing_subscriber::layer::SubscriberExt;
use tracing_subscriber::registry;

use super::{Exception, critical_line, json_lines};
use crate::settings::LogLevel;
use crate::telemetry::{SPAN_TARGET, spans};

const SECRET: &str = "hunter2-marker";

/// The lines written while `act` runs, as they are.
fn text_of(level: LogLevel, act: impl FnOnce()) -> String {
    let text = Arc::new(Mutex::new(String::new()));
    let written = Arc::clone(&text);
    let logs = json_lines(level, move |line: &str| {
        written.lock().unwrap().push_str(line);
    });
    let tracer_provider = SdkTracerProvider::builder().build();
    let subscriber = registry().with(logs).with(spans(&tracer_provider));
    with_default(subscriber, act);
    let text = text.lock().unwrap();
    text.clone()
}

fn lines_of(level: LogLevel, act: impl FnOnce()) -> Vec<Value> {
    text_of(level, act)
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect()
}

fn line_of(act: impl FnOnce()) -> Value {
    let mut lines = lines_of(LogLevel::Debug, act);
    assert_eq!(lines.len(), 1, "{lines:?}");
    lines.remove(0)
}

/// Whether the text is the instant of the test, in UTC, in the form of the contract.
fn is_now(text: &str) -> bool {
    const DAY: u64 = 86_400;
    let shape: String = text
        .chars()
        .map(|character| {
            if character.is_ascii_digit() {
                '0'
            } else {
                character
            }
        })
        .collect();
    if shape != "0000-00-00T00:00:00.000000Z" {
        return false;
    }
    let [hour, minute, second] = [11, 14, 17].map(|at| text[at..at + 2].parse::<u64>().unwrap());
    let written = hour * 3_600 + minute * 60 + second;
    let now = UNIX_EPOCH.elapsed().unwrap().as_secs() % DAY;
    (now + DAY - written) % DAY < 60
}

mod rust_r5 {
    use super::*;

    /// The keys that `contract/settings.md` puts on every line.
    fn keys_of_the_contract() -> BTreeSet<String> {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../../../contract/settings.md");
        let text = fs::read_to_string(path).unwrap();
        let (_, section) = text.split_once("\n## Log lines\n").unwrap();
        section
            .lines()
            .filter_map(|line| line.strip_prefix("| `")?.split_once('`'))
            .map(|(key, _)| key.to_owned())
            .collect()
    }

    #[test]
    fn a_line_has_the_keys_of_the_contract_and_its_own_fields() {
        let line = line_of(|| {
            tracing::info!(item_count = 3, is_new = true, name = "a chair", "created");
        });

        let mut expected = keys_of_the_contract();
        assert_eq!(expected.len(), 6);
        expected.extend(["logger", "item_count", "is_new", "name"].map(str::to_owned));
        let keys: BTreeSet<_> = line.as_object().unwrap().keys().cloned().collect();
        assert_eq!(keys, expected);
        assert!(is_now(line["timestamp"].as_str().unwrap()), "{line}");
        assert_eq!(line["level"], "INFO");
        assert_eq!(line["message"], "created");
        assert_eq!(line["logger"], "app_core::logs::tests::rust_r5");
        assert_eq!(line["item_count"], 3);
        assert_eq!(line["is_new"], true);
        assert_eq!(line["name"], "a chair");
        for key in ["request_id", "trace_id", "span_id"] {
            assert_eq!(line[key], Value::Null, "{key}");
        }
    }

    #[test]
    fn a_field_never_replaces_a_key_of_the_contract() {
        let line = line_of(|| {
            tracing::warn!(
                level = "none",
                timestamp = "none",
                request_id = "none",
                trace_id = "none",
                span_id = "none",
                logger = "none",
                "kept"
            );
        });

        assert_eq!(line["level"], "WARNING");
        assert!(is_now(line["timestamp"].as_str().unwrap()), "{line}");
        for key in ["request_id", "trace_id", "span_id"] {
            assert_eq!(line[key], Value::Null, "{key}");
        }
        assert_eq!(line["logger"], "app_core::logs::tests::rust_r5");
    }

    #[test]
    fn a_message_that_is_not_a_text_is_still_the_only_message() {
        let text = text_of(LogLevel::Info, || {
            tracing::info!(message = 3);
            tracing::info!(message = true);
        });

        // As text: reading the JSON would hide a key written twice.
        assert_eq!(text.matches("\"message\":").count(), 2, "{text}");
        assert!(text.contains(r#""message":"3""#), "{text}");
        assert!(text.contains(r#""message":"true""#), "{text}");
    }

    #[test]
    fn a_line_break_in_an_event_does_not_break_the_line() {
        let text = text_of(LogLevel::Info, || {
            tracing::info!(name = "a\nb", "two\nlines");
        });

        assert_eq!(text.matches('\n').count(), 1);
        assert!(text.ends_with('\n'));
    }

    #[test]
    fn each_level_writes_itself_and_those_above() {
        let write_all = || {
            tracing::trace!("trace");
            tracing::debug!("debug");
            tracing::info!("info");
            tracing::warn!("warning");
            tracing::error!("error");
        };
        for (level, expected) in [
            (LogLevel::Debug, &["DEBUG", "INFO", "WARNING", "ERROR"][..]),
            (LogLevel::Info, &["INFO", "WARNING", "ERROR"]),
            (LogLevel::Warning, &["WARNING", "ERROR"]),
            (LogLevel::Error, &["ERROR"]),
            (LogLevel::Critical, &[]),
        ] {
            let lines = lines_of(level, write_all);
            let levels: Vec<_> = lines.iter().map(|line| &line["level"]).collect();
            assert_eq!(levels, expected, "{level:?}");
        }
    }

    #[test]
    fn a_critical_line_has_the_same_keys() {
        let text = critical_line("cannot start", None);
        assert!(text.ends_with("}\n"), "{text}");
        let line: Value = serde_json::from_str(&text).unwrap();

        let keys: BTreeSet<_> = line.as_object().unwrap().keys().cloned().collect();
        assert_eq!(keys, keys_of_the_contract());
        assert_eq!(line["level"], "CRITICAL");
        assert_eq!(line["message"], "cannot start");
        assert!(is_now(line["timestamp"].as_str().unwrap()), "{line}");
    }
}

mod rust_r25 {
    use super::*;

    #[test]
    fn a_line_names_the_open_span_whatever_the_level() {
        let mut opened = None;
        let lines = lines_of(LogLevel::Error, || {
            let span = tracing::info_span!(target: SPAN_TARGET, "work");
            span.in_scope(|| {
                let context = opentelemetry::Context::current();
                opened = Some(context.span().span_context().clone());
                tracing::error!("inside");
            });
            tracing::error!("outside");
        });

        let opened = opened.unwrap();
        assert!(opened.is_valid());
        assert_eq!(lines[0]["trace_id"], opened.trace_id().to_string());
        assert_eq!(lines[0]["span_id"], opened.span_id().to_string());
        assert_eq!(lines[0]["trace_id"].as_str().unwrap().len(), 32);
        assert_eq!(lines[0]["span_id"].as_str().unwrap().len(), 16);
        assert_eq!(lines[1]["trace_id"], Value::Null);
        assert_eq!(lines[1]["span_id"], Value::Null);
    }

    #[test]
    fn a_secret_is_written_neither_from_a_field_nor_from_the_message() {
        let text = text_of(LogLevel::Debug, || {
            tracing::info!(password = SECRET, "login");
            tracing::info!(address = %format!("https://user:{SECRET}@host"), "call");
            tracing::info!(api_key = ?SECRET, "call");
            tracing::info!(reset_token = 7_654_321, "call");
            tracing::info!("failed with token={SECRET}");
        });

        assert_eq!(text.lines().count(), 5);
        assert!(!text.contains(SECRET), "{text}");
        assert_eq!(text.matches("[redacted]").count(), 5, "{text}");
        let critical = critical_line(&format!("token={SECRET}"), None);
        assert!(critical.contains("[redacted]"), "{critical}");
        assert!(!critical.contains(SECRET), "{critical}");
    }

    #[test]
    fn an_error_given_as_a_value_is_not_written() {
        let error = std::io::Error::other(SECRET);
        let error: &(dyn std::error::Error + 'static) = &error;

        let line = line_of(|| tracing::error!(cause = error, "failed"));

        assert_eq!(line["cause"], "[redacted]");
    }

    #[test]
    fn an_exception_is_one_object_with_its_type_and_its_frames() {
        let expected = json!({"type": "some::Error", "stack": "at a.rs:1:2"});

        let line = line_of(|| {
            tracing::error!(
                exception.r#type = "some::Error",
                exception.stack = "at a.rs:1:2",
                "failed"
            );
        });
        assert_eq!(line["exception"], expected);

        let exception = Exception {
            kind: "some::Error",
            stack: "at a.rs:1:2",
        };
        let critical: Value =
            serde_json::from_str(&critical_line("failed", Some(exception))).unwrap();
        assert_eq!(critical["exception"], expected);
    }

    /// The `::` of a path is not the `:` that comes before a secret.
    #[test]
    fn the_type_and_the_frames_of_an_exception_keep_the_names_that_look_like_secrets() {
        let exception = Exception {
            kind: "password_hash::errors::Error",
            stack: "at a.rs:1:2\napp_auth::session_token::verify",
        };
        let expected = json!({"type": exception.kind, "stack": exception.stack});

        let line = line_of(|| {
            tracing::error!(
                exception.r#type = exception.kind,
                exception.stack = exception.stack,
                "failed"
            );
        });
        assert_eq!(line["exception"], expected);
        let critical: Value =
            serde_json::from_str(&critical_line("failed", Some(exception))).unwrap();
        assert_eq!(critical["exception"], expected);
    }

    /// `SQLx` writes a wrong line of the password file, and the errors of the server.
    #[test]
    fn no_text_of_a_library_is_written() {
        let text = text_of(LogLevel::Debug, || {
            tracing::warn!(
                target: "sqlx_postgres::options::pgpass",
                line = SECRET,
                error = %SECRET,
                raw = ?SECRET,
                attempts = 3,
                "Malformed line: {SECRET}"
            );
            tracing::warn!(target: "application", line = SECRET, "not ours");
        });

        assert!(!text.contains(SECRET), "{text}");
        assert!(!text.contains("not ours"), "{text}");
        let line: Value = serde_json::from_str(text.lines().next().unwrap()).unwrap();
        assert_eq!(line["level"], "WARNING");
        assert_eq!(line["logger"], "sqlx_postgres::options::pgpass");
        assert_eq!(line["attempts"], 3);
        for field in ["line", "error", "raw"] {
            assert_eq!(line[field], "[redacted]", "{field}");
        }
        // The name of the event, which is written in the code of the library.
        let message = line["message"].as_str().unwrap();
        assert!(message.starts_with("event "), "{message}");
    }

    #[test]
    fn the_texts_of_our_own_crates_are_written() {
        for target in ["app", "app.access", "app::health", "app_core::database"] {
            // The target of an event is a constant: one event for each.
            let line = line_of(|| match target {
                "app" => tracing::info!(target: "app", name = "a chair", "created"),
                "app.access" => tracing::info!(target: "app.access", name = "a chair", "created"),
                "app::health" => tracing::info!(target: "app::health", name = "a chair", "created"),
                _ => tracing::info!(target: "app_core::database", name = "a chair", "created"),
            });
            assert_eq!(line["message"], "created", "{target}");
            assert_eq!(line["name"], "a chair", "{target}");
        }
    }

    /// The HTTP libraries write the address of each call, which may be a secret.
    #[test]
    fn the_http_libraries_and_the_exporters_write_only_their_warnings() {
        let lines = lines_of(LogLevel::Debug, || {
            tracing::debug!(target: "hyper_util::client::legacy::pool", "address");
            tracing::info!(target: "opentelemetry-otlp", "address");
            tracing::info!(target: "h2::client", "address");
            tracing::warn!(name: "Export.Failed", target: "opentelemetry_sdk", "");
            tracing::info!(target: "hyperion", "not one of them");
        });

        let loggers: Vec<_> = lines.iter().map(|line| &line["logger"]).collect();
        assert_eq!(loggers, ["opentelemetry_sdk", "hyperion"]);
        assert_eq!(lines[0]["message"], "Export.Failed");
    }
}
