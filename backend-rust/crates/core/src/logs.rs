//! JSON logs, one object per line (`contract/settings.md`, "Log lines"; ADR-0050). Each line has
//! the identifiers of the request and of the open span; the names and the texts that look like a
//! secret are redacted.

use std::error::Error;
use std::fmt::Debug;
use std::io::Write;

use opentelemetry::Context;
use opentelemetry::trace::TraceContextExt;
use serde::Serialize;
use serde_json::{Map, Value, json};
use tracing::field::{Field, Visit};
use tracing::level_filters::LevelFilter;
use tracing::{Event, Level, Metadata, Subscriber};
use tracing_subscriber::filter::filter_fn;
use tracing_subscriber::layer;
use tracing_subscriber::registry::LookupSpan;
use tracing_subscriber::{Layer, layer::Filter};

use crate::clock::utc_now_text;
use crate::redaction::{REDACTED, redact_field, redact_text};
use crate::request_id::current_request_id;
use crate::settings::LogLevel;

/// The libraries that write the address of each call, which may be a secret, below `WARNING`.
const QUIET_LIBRARIES: [&str; 5] = ["h2", "hyper", "hyper_util", "opentelemetry", "rustls"];

/// The start of the targets of our own crates. The texts of every other event are not written:
/// a library may put anything there, as `SQLx` does with a line of the password file. Its line
/// keeps the event's name, its numbers and its booleans (RUST-D66).
const OUR_CRATES: &str = "app";

/// What a line says of an error or a panic: never its message, which may quote a value.
#[derive(Clone, Copy, Debug)]
pub struct Exception<'a> {
    pub kind: &'a str,
    pub stack: &'a str,
}

/// The layer that hands `write` one line per event of `level` or above.
pub fn json_lines<S>(level: LogLevel, write: impl Fn(&str) + Send + Sync + 'static) -> impl Layer<S>
where
    S: Subscriber + for<'span> LookupSpan<'span>,
{
    JsonLines { write }.with_filter(events_from(level))
}

/// The line of what ends the process or a request, written whatever the level, even before the
/// logs are started.
#[must_use]
pub fn critical_line(message: &str, exception: Option<Exception<'_>>) -> String {
    let mut fields = Map::new();
    if let Some(Exception { kind, stack }) = exception {
        fields.insert(
            "exception".to_owned(),
            json!({"type": kind, "stack": stack}),
        );
    }
    text_of(&Line {
        timestamp: utc_now_text(),
        level: "CRITICAL",
        message: redact_text(message),
        identifiers: current_identifiers(),
        fields,
    })
}

/// Writes one line, with its line break, in one call: lines of two threads do not mix.
pub fn write_to_stderr(line: &str) {
    // Nowhere is left to report that standard error is closed.
    let _ = std::io::stderr().write_all(line.as_bytes());
}

#[derive(Serialize)]
struct Line {
    timestamp: String,
    level: &'static str,
    message: String,
    #[serde(flatten)]
    identifiers: Identifiers,
    #[serde(flatten)]
    fields: Map<String, Value>,
}

/// Always written, `null` when there is nothing to put in them.
#[derive(Serialize)]
#[expect(
    clippy::struct_field_names,
    reason = "these are the keys of the contract"
)]
struct Identifiers {
    request_id: Option<String>,
    trace_id: Option<String>,
    span_id: Option<String>,
}

fn current_identifiers() -> Identifiers {
    let span = Context::map_current(|context| context.span().span_context().clone());
    let is_open = span.is_valid();
    Identifiers {
        request_id: current_request_id(),
        trace_id: is_open.then(|| span.trace_id().to_string()),
        span_id: is_open.then(|| span.span_id().to_string()),
    }
}

fn text_of(line: &Line) -> String {
    // The keys are texts and the values are JSON already: nothing is left to refuse.
    serde_json::to_string(line).map_or_else(|_| String::new(), |text| text + "\n")
}

fn events_from<S>(level: LogLevel) -> impl Filter<S> {
    let minimum = match level {
        LogLevel::Debug => LevelFilter::DEBUG,
        LogLevel::Info => LevelFilter::INFO,
        LogLevel::Warning => LevelFilter::WARN,
        LogLevel::Error => LevelFilter::ERROR,
        // `tracing` has no such level: only `critical_line` writes one.
        LogLevel::Critical => LevelFilter::OFF,
    };
    filter_fn(move |metadata| {
        metadata.is_event()
            && *metadata.level() <= minimum
            && (*metadata.level() <= Level::WARN || !is_quiet(metadata.target()))
    })
    .with_max_level_hint(minimum)
}

fn is_quiet(target: &str) -> bool {
    QUIET_LIBRARIES.iter().any(|library| is_of(target, library))
}

/// Whether the target is this crate, one of its modules (`hyper::proto`) or one of its companions
/// (`opentelemetry-otlp`, `app_core`).
fn is_of(target: &str, name: &str) -> bool {
    target
        .strip_prefix(name)
        .is_some_and(|rest| !rest.starts_with(|next: char| next.is_ascii_alphanumeric()))
}

fn level_name(metadata: &Metadata<'_>) -> &'static str {
    match *metadata.level() {
        Level::ERROR => "ERROR",
        Level::WARN => "WARNING",
        Level::INFO => "INFO",
        Level::DEBUG | Level::TRACE => "DEBUG",
    }
}

struct JsonLines<W> {
    write: W,
}

impl<S, W> Layer<S> for JsonLines<W>
where
    S: Subscriber,
    W: Fn(&str) + Send + Sync + 'static,
{
    fn on_event(&self, event: &Event<'_>, _: layer::Context<'_, S>) {
        let metadata = event.metadata();
        let mut fields = Fields {
            // An unknown target is a library's.
            is_of_a_library: !is_of(metadata.target(), OUR_CRATES),
            ..Fields::default()
        };
        event.record(&mut fields);
        fields
            .others
            .insert("logger".to_owned(), metadata.target().to_owned().into());
        (self.write)(&text_of(&Line {
            timestamp: utc_now_text(),
            level: level_name(metadata),
            message: if fields.is_of_a_library {
                metadata.name().to_owned()
            } else {
                fields.message
            },
            identifiers: current_identifiers(),
            fields: fields.others,
        }));
    }
}

/// The fields of an event, already redacted.
#[derive(Default)]
struct Fields {
    is_of_a_library: bool,
    message: String,
    others: Map<String, Value>,
}

impl Fields {
    /// A field never replaces a key that every line has.
    fn insert(&mut self, name: &str, value: Value) {
        match name {
            "timestamp" | "level" | "request_id" | "trace_id" | "span_id" => {}
            "message" => {
                self.message = value
                    .as_str()
                    .map_or_else(|| value.to_string(), redact_text);
            }
            _ if self.is_of_a_library && value.is_string() => {
                self.others.insert(name.to_owned(), REDACTED.into());
            }
            // Names of the code, where `session_token::verify` looks like a secret and is none.
            "exception.type" => self.insert_in_exception("type", value),
            "exception.stack" => self.insert_in_exception("stack", value),
            _ => {
                self.others
                    .insert(name.to_owned(), redact_field(name, value));
            }
        }
    }

    fn insert_in_exception(&mut self, part: &str, value: Value) {
        let exception = self.others.entry("exception").or_insert_with(|| json!({}));
        if let Some(exception) = exception.as_object_mut() {
            exception.insert(part.to_owned(), value);
        }
    }
}

impl Visit for Fields {
    fn record_debug(&mut self, field: &Field, value: &dyn Debug) {
        self.insert(field.name(), format!("{value:?}").into());
    }

    fn record_str(&mut self, field: &Field, value: &str) {
        self.insert(field.name(), value.into());
    }

    fn record_bool(&mut self, field: &Field, value: bool) {
        self.insert(field.name(), value.into());
    }

    fn record_i64(&mut self, field: &Field, value: i64) {
        self.insert(field.name(), value.into());
    }

    fn record_u64(&mut self, field: &Field, value: u64) {
        self.insert(field.name(), value.into());
    }

    fn record_f64(&mut self, field: &Field, value: f64) {
        self.insert(field.name(), value.into());
    }

    /// The text of an error may quote a value (ADR-0083).
    fn record_error(&mut self, field: &Field, _: &(dyn Error + 'static)) {
        self.insert(field.name(), REDACTED.into());
    }
}

#[cfg(test)]
mod tests;
