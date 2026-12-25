//! What the process records of a panic: where it happened, never what it says, which may quote a
//! value (ADR-0050, ADR-0179 rule 8). Rust's own hook writes the message.

use std::backtrace::Backtrace;
use std::panic::{PanicHookInfo, set_hook};

use app_core::logs::{Exception, critical_line, write_to_stderr};
use app_core::telemetry::record_exception;

const KIND: &str = "panic";

/// Replaces Rust's hook for the whole process. It writes its line itself, since a panic may come
/// before the logs are started.
pub(crate) fn write_panics_without_their_message() {
    set_hook(Box::new(|panic| write_to_stderr(&report(panic))));
}

/// Puts the panic on the open span, and returns its line.
pub(crate) fn report(panic: &PanicHookInfo<'_>) -> String {
    let place = panic
        .location()
        .map_or_else(|| "an unknown place".to_owned(), ToString::to_string);
    let stack = format!("at {place}\n{}", Backtrace::force_capture());
    record_exception(KIND, &stack);
    let exception = Exception {
        kind: KIND,
        stack: &stack,
    };
    critical_line("a panic", Some(exception))
}

#[cfg(test)]
mod tests {
    use std::panic::{catch_unwind, set_hook};
    use std::sync::mpsc::channel;

    use serde_json::Value;

    use super::report;

    #[test]
    fn a_panic_is_reported_by_its_place_and_not_by_its_message() {
        let (sender, reports) = channel();
        set_hook(Box::new(move |panic| {
            sender.send(report(panic)).unwrap();
        }));

        catch_unwind(|| panic!("{}", "marker-7c1f")).unwrap_err();

        let written = reports.recv().unwrap();
        assert!(!written.contains("marker-7c1f"), "{written}");
        assert_eq!(written.lines().count(), 1, "{written}");
        let line: Value = serde_json::from_str(&written).unwrap();
        assert_eq!(line["level"], "CRITICAL");
        assert_eq!(line["message"], "a panic");
        assert_eq!(line["exception"]["type"], "panic");
        let stack = line["exception"]["stack"].as_str().unwrap();
        assert!(stack.starts_with("at crates/app/src/panics.rs:"), "{stack}");
        assert!(stack.contains("panics::tests"), "{stack}");
    }
}
