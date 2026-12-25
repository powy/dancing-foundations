//! What is not an outcome a caller handles: a bug, an outage, a timeout (ADR-0179, rule 4).

use std::any::type_name;
use std::fmt::{self, Debug, Display};
use std::panic::Location;

use axum::response::{IntoResponse, Response};

use crate::problems::{Code, Problem};
use crate::telemetry::record_exception;

/// The one type of a failure. Any library error becomes one with `?`; a business outcome never
/// does. Answered as a response, it is a generic `500`; the logs and the span get the type of the
/// error and the place of the `?`, never its text, which may quote a value (RUST-D63).
pub struct Failure {
    error: anyhow::Error,
    kind: &'static str,
    place: &'static Location<'static>,
}

impl<E: Into<anyhow::Error>> From<E> for Failure {
    #[track_caller]
    fn from(error: E) -> Self {
        Self {
            error: error.into(),
            kind: type_name::<E>(),
            place: Location::caller(),
        }
    }
}

/// The failure and its causes, on one line. For a process that does not start: its errors come
/// from the settings and the machine, not from a request.
impl Display for Failure {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{:#}", self.error)
    }
}

impl Debug for Failure {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        Debug::fmt(&self.error, formatter)
    }
}

impl IntoResponse for Failure {
    fn into_response(self) -> Response {
        let stack = format!("at {}", self.place);
        record_exception(self.kind, &stack);
        tracing::error!(
            exception.r#type = self.kind,
            exception.stack = stack,
            "the request failed"
        );
        Problem::new(Code::InternalError).into_response()
    }
}
