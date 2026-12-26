//! What is not an outcome a caller handles: a bug, an outage, a timeout (ADR-0179, rule 4).

use std::fmt::{self, Debug, Display};

use axum::response::{IntoResponse, Response};

use crate::problems::{Code, Problem};

/// The one type of a failure. Any library error becomes one with `?`; a business outcome never
/// does. Answered as a response, it is a generic `500`: its causes go to the logs only.
pub struct Failure(anyhow::Error);

impl<E: Into<anyhow::Error>> From<E> for Failure {
    fn from(error: E) -> Self {
        Self(error.into())
    }
}

/// The failure and its causes, on one line.
impl Display for Failure {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{:#}", self.0)
    }
}

impl Debug for Failure {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        Debug::fmt(&self.0, formatter)
    }
}

impl IntoResponse for Failure {
    fn into_response(self) -> Response {
        tracing::error!(causes = %self, "the request failed");
        Problem::new(Code::InternalError).into_response()
    }
}
