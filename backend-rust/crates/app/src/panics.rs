//! What the process writes of a panic: where it happened, never what it says, which may quote a
//! value (ADR-0050, ADR-0179 rule 8). Rust's own hook writes the message.

use std::backtrace::Backtrace;
use std::io::Write;
use std::panic::{PanicHookInfo, set_hook};

/// Replaces Rust's hook for the whole process. On standard error, until the logs are built.
pub(crate) fn write_panics_without_their_message() {
    set_hook(Box::new(|panic| {
        // Nowhere is left to report that standard error is closed.
        let _ = writeln!(std::io::stderr(), "{}", report(panic));
    }));
}

fn report(panic: &PanicHookInfo<'_>) -> String {
    let place = panic
        .location()
        .map_or_else(|| "an unknown place".to_owned(), ToString::to_string);
    format!("panic at {place}\n{}", Backtrace::force_capture())
}

#[cfg(test)]
mod tests {
    use std::panic::{catch_unwind, set_hook};
    use std::sync::mpsc::channel;

    use super::report;

    #[test]
    fn a_panic_is_reported_by_its_place_and_not_by_its_message() {
        let (sender, reports) = channel();
        set_hook(Box::new(move |panic| {
            sender.send(report(panic)).unwrap();
        }));

        catch_unwind(|| panic!("{}", "marker-7c1f")).unwrap_err();

        let written = reports.recv().unwrap();
        assert!(
            written.starts_with("panic at crates/app/src/panics.rs:"),
            "{written}"
        );
        assert!(written.contains("panics::tests"), "{written}");
        assert!(!written.contains("marker-7c1f"), "{written}");
    }
}
