//! The routes of an assembly, as a list a test can walk: a `Router` does not show its own.

use axum::handler::Handler;
use axum::http::HeaderValue;
use axum::http::header::ALLOW;
use axum::routing::{MethodRouter, get};

use crate::problems::{Code, Problem};

const GET_ONLY: HeaderValue = HeaderValue::from_static("GET");

/// An address, with what answers each method.
pub type Route<S> = (&'static str, MethodRouter<S>);

/// A route that answers `GET` and nothing else, `HEAD` included, as the contract has it
/// (CONF-ERR-011). Axum's own `get` answers `HEAD` too and says so in `Allow`.
pub fn get_only<S, H, T>(handler: H) -> MethodRouter<S>
where
    S: Clone + Send + Sync + 'static,
    H: Handler<T, S>,
    T: 'static,
{
    let refuse = || async { Problem::new(Code::MethodNotAllowed).with_header(ALLOW, GET_ONLY) };
    get(handler).head(refuse).fallback(refuse)
}
