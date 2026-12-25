//! The error responses: problem details with a public code (ADR-0083, ADR-0179).
//!
//! A response holds a code of the contract, the parameters that code allows, the fields in error
//! and the request's identifier. Nothing else can enter it: no message of a library, no submitted
//! value.

use axum::http::header::CONTENT_TYPE;
use axum::http::{HeaderMap, HeaderName, HeaderValue, StatusCode};
use axum::response::{IntoResponse, Response};
use serde::Serialize;
use serde_json::json;

use crate::request_id::current_request_id;

include!(concat!(env!("OUT_DIR"), "/problem_codes.rs"));

pub const PROBLEM_MEDIA_TYPE: &str = "application/problem+json";

impl Code {
    #[must_use]
    pub fn status(&self) -> StatusCode {
        // The build refuses a status that is not one.
        StatusCode::from_u16(self.description().0).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR)
    }
}

/// One step of the way to a field in error.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(untagged)]
pub enum Segment {
    Name(String),
    Position(usize),
}

/// A field in error: the source of the value (`body`, `query`, `path`), then the way to it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FieldError {
    location: Vec<Segment>,
    code: FieldCode,
}

impl FieldError {
    /// A name that is not shaped like the one of a field may be what the caller chose to send: it
    /// is written `*`.
    #[must_use]
    pub fn new(source: &'static str, path: Vec<Segment>, code: FieldCode) -> Self {
        let location = std::iter::once(Segment::Name(source.to_owned()))
            .chain(path.into_iter().map(public_segment))
            .collect();
        Self { location, code }
    }
}

fn public_segment(segment: Segment) -> Segment {
    match segment {
        Segment::Name(name) if !is_field_name(&name) => Segment::Name("*".to_owned()),
        Segment::Name(_) | Segment::Position(_) => segment,
    }
}

fn is_field_name(name: &str) -> bool {
    (1..=64).contains(&name.len())
        && name
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
}

/// An error response being built. Its status, its title and its type are those of its code.
#[derive(Clone, Debug)]
pub struct Problem {
    code: Code,
    errors: Vec<FieldError>,
    headers: HeaderMap,
}

impl Problem {
    #[must_use]
    pub fn new(code: Code) -> Self {
        Self {
            code,
            errors: Vec::new(),
            headers: HeaderMap::new(),
        }
    }

    #[must_use]
    pub fn with_errors(self, errors: Vec<FieldError>) -> Self {
        Self { errors, ..self }
    }

    /// Adds a header the status gives a meaning to, such as `Allow` or `Retry-After`.
    #[must_use]
    pub fn with_header(mut self, name: HeaderName, value: HeaderValue) -> Self {
        self.headers.insert(name, value);
        self
    }
}

impl IntoResponse for Problem {
    fn into_response(self) -> Response {
        let (_, title, problem_type) = self.code.description();
        let status = self.code.status();
        let errors: Vec<_> = self
            .errors
            .iter()
            .map(|field| {
                json!({
                    "location": field.location,
                    "code": field.code.name(),
                    "params": field.code.params(),
                })
            })
            .collect();
        let body = json!({
            "type": problem_type,
            "title": title,
            "status": status.as_u16(),
            "code": self.code.name(),
            "params": self.code.params(),
            "errors": errors,
            "request_id": current_request_id(),
        });
        let media_type = [(CONTENT_TYPE, HeaderValue::from_static(PROBLEM_MEDIA_TYPE))];
        (status, self.headers, media_type, body.to_string()).into_response()
    }
}

#[cfg(test)]
mod tests;
