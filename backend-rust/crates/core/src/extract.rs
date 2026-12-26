//! How a route reads a request. These extractors replace Axum's, whose refusals are plain text
//! that may quote what was sent (ADR-0179); `clippy.toml` and the features of `axum` in
//! `Cargo.toml` leave no other for JSON, a query or an address. Nothing refuses `Bytes` and
//! `String` as extractors: a handler never takes them.
//!
//! What they refuse is the shape of a value. serde stops at the first fault, so a refusal lists
//! at least one (RUST-D12), and every query parameter the route does not know.

use std::collections::HashSet;
use std::future::ready;

use axum::body::{Bytes, HttpBody};
use axum::extract::path::ErrorKind;
use axum::extract::rejection::PathRejection;
use axum::extract::{FromRequest, FromRequestParts, Request};
use axum::http::header::CONTENT_TYPE;
use axum::http::request::Parts;
use axum::http::{HeaderMap, HeaderValue, StatusCode};
use axum::response::{IntoResponse, Response};
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use url::form_urlencoded;

use crate::failure::Failure;
use crate::problems::{Code, FieldCode, FieldError, Problem, Segment};
use fields::declared_fields;
use shape_faults::{code_of, field_in_error, names_no_declared_field};
use strict_json::StrictJson;

mod fields;
mod shape_faults;
mod strict_json;

/// The JSON body of a request, or of a response.
#[derive(Clone, Copy, Debug)]
pub struct ApiJson<T>(pub T);

/// The query of a request. A route that takes no parameter reads `ApiQuery<NoParameters>`, or it
/// would ignore those it is sent.
#[derive(Clone, Copy, Debug)]
pub struct ApiQuery<T>(pub T);

/// The parameters in the address of a route, read into a struct with a field for each.
#[derive(Clone, Copy, Debug)]
pub struct ApiPath<T>(pub T);

#[derive(Clone, Copy, Debug, Deserialize)]
pub struct NoParameters {}

impl<T: DeserializeOwned, S: Send + Sync> FromRequest<S> for ApiJson<T> {
    type Rejection = Problem;

    async fn from_request(request: Request, state: &S) -> Result<Self, Problem> {
        if !request.body().is_end_stream() && names_another_media_type(request.headers()) {
            return Err(Problem::new(Code::UnsupportedMediaType));
        }
        let body = Bytes::from_request(request, state)
            .await
            .map_err(|rejection| {
                Problem::new(if rejection.status() == StatusCode::PAYLOAD_TOO_LARGE {
                    Code::PayloadTooLarge
                } else {
                    Code::BadRequest
                })
            })?;
        parse_json(&body).map(Self)
    }
}

impl<T: Serialize> IntoResponse for ApiJson<T> {
    fn into_response(self) -> Response {
        let media_type = [(CONTENT_TYPE, HeaderValue::from_static("application/json"))];
        match serde_json::to_vec(&self.0) {
            Ok(body) => (media_type, body).into_response(),
            Err(error) => Failure::from(error).into_response(),
        }
    }
}

/// A body with no media type is read as JSON (CONF-ERR-008), as `application/json` and every
/// `application/…+json` are.
fn names_another_media_type(headers: &HeaderMap) -> bool {
    headers.get(CONTENT_TYPE).is_some_and(|value| {
        let media_type = value
            .to_str()
            .unwrap_or_default()
            .split(';')
            .next()
            .unwrap_or_default()
            .trim()
            .to_ascii_lowercase();
        media_type != "application/json"
            && !(media_type.starts_with("application/") && media_type.ends_with("+json"))
    })
}

fn parse_json<T: DeserializeOwned>(body: &[u8]) -> Result<T, Problem> {
    if body.is_empty() {
        return Err(refused(FieldError::new(
            "body",
            Vec::new(),
            FieldCode::Required,
        )));
    }
    // First on its own: a body that is not JSON is malformed even when a fault of shape comes
    // before the place where it breaks. The last of a repeated field is kept.
    let json: Value = serde_json::from_slice(body).map_err(|_| {
        let body = FieldError::new("body", Vec::new(), FieldCode::InvalidJson);
        Problem::new(Code::MalformedJson).with_errors(vec![body])
    })?;
    serde_path_to_error::deserialize(StrictJson(json)).map_err(|error| {
        refused(field_in_error(
            "body",
            error.path(),
            &error.inner().to_string(),
        ))
    })
}

fn refused(field: FieldError) -> Problem {
    Problem::new(Code::ValidationFailed).with_errors(vec![field])
}

impl<T: DeserializeOwned + Send, S: Send + Sync> FromRequestParts<S> for ApiQuery<T> {
    type Rejection = Problem;

    fn from_request_parts(
        parts: &mut Parts,
        _state: &S,
    ) -> impl Future<Output = Result<Self, Problem>> {
        let query = parts.uri.query().unwrap_or_default();
        ready(parse_query(query.as_bytes()).map(Self))
    }
}

fn parse_query<T: DeserializeOwned>(query: &[u8]) -> Result<T, Problem> {
    let unknown = unknown_parameters(query, declared_fields::<T>());
    if !unknown.is_empty() {
        return Err(Problem::new(Code::ValidationFailed).with_errors(unknown));
    }
    let parameters = serde_urlencoded::Deserializer::new(form_urlencoded::parse(query));
    serde_path_to_error::deserialize(parameters).map_err(|error| {
        refused(field_in_error(
            "query",
            error.path(),
            &error.inner().to_string(),
        ))
    })
}

/// One entry for each parameter the route does not declare, however often it is sent.
fn unknown_parameters(query: &[u8], declared: &[&str]) -> Vec<FieldError> {
    let mut seen = HashSet::new();
    form_urlencoded::parse(query)
        .filter(|(name, _)| !declared.contains(&name.as_ref()))
        .filter(|(name, _)| seen.insert(name.clone()))
        .map(|(name, _)| {
            FieldError::new(
                "query",
                vec![Segment::Name(name.into_owned())],
                FieldCode::UnknownParameter,
            )
        })
        .collect()
}

impl<T: DeserializeOwned + Send, S: Send + Sync> FromRequestParts<S> for ApiPath<T> {
    type Rejection = Problem;

    #[expect(
        clippy::disallowed_types,
        reason = "the one place that turns its refusals into problems"
    )]
    async fn from_request_parts(parts: &mut Parts, state: &S) -> Result<Self, Problem> {
        axum::extract::Path::from_request_parts(parts, state)
            .await
            .map(|axum::extract::Path(parameters)| Self(parameters))
            .map_err(path_problem)
    }
}

fn path_problem(rejection: PathRejection) -> Problem {
    let PathRejection::FailedToDeserializePathParams(error) = rejection else {
        return misdeclared_route();
    };
    let (name, code) = match error.into_kind() {
        ErrorKind::ParseErrorAtKey { key, .. } => (Some(key), FieldCode::InvalidType),
        ErrorKind::DeserializeError { key, message, .. } => (Some(key), code_of(&message)),
        ErrorKind::InvalidUtf8InPathParam { key } => (Some(key), FieldCode::InvalidFormat),
        // An enum, or a type with a rule of its own (`try_from`): Axum does not say which.
        ErrorKind::Message(message) if !names_no_declared_field(&message) => {
            (None, code_of(&message))
        }
        // Those a struct with a field for each parameter never meets.
        ErrorKind::WrongNumberOfParameters { .. }
        | ErrorKind::ParseErrorAtIndex { .. }
        | ErrorKind::ParseError { .. }
        | ErrorKind::UnsupportedType { .. }
        | ErrorKind::Message(_)
        | _ => return misdeclared_route(),
    };
    let path = name.map(Segment::Name).into_iter().collect();
    refused(FieldError::new("path", path, code))
}

/// The struct a route reads does not match its address: a bug, whatever was sent.
fn misdeclared_route() -> Problem {
    tracing::error!("a route reads parameters its address does not have");
    Problem::new(Code::InternalError)
}

#[cfg(test)]
mod tests;
