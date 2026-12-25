//! The public assembly: its routes and the layers around them.

use std::any::Any;
use std::time::Duration;

use app_core::problems::{Code, Problem};
use app_core::request_id::identify_request;
use app_core::request_trace::{RequestMetrics, record_request};
use app_core::routing::Route;
use axum::Router;
use axum::middleware::{from_fn, from_fn_with_state};
use axum::response::{IntoResponse, Response};
use sqlx::PgPool;
use tower_http::catch_panic::CatchPanicLayer;

use crate::health::{self, ShutdownFlag};

/// What the routes and the layers around them share.
#[derive(Clone, Debug)]
pub(crate) struct AppState {
    pub(crate) database: PgPool,
    pub(crate) readiness_timeout: Duration,
    pub(crate) request_metrics: RequestMetrics,
    pub(crate) shutdown: ShutdownFlag,
}

/// Every route of the assembly.
pub(crate) fn routes() -> Vec<Route<AppState>> {
    health::routes()
}

/// Puts the routes behind the layers. Every request that reaches the router is answered by a route
/// or with a problem (RUST-R15); the HTTP library refuses by itself what it cannot parse
/// (RUST-D59).
pub(crate) fn assemble(routes: Vec<Route<AppState>>, state: AppState) -> Router {
    routes
        .into_iter()
        .fold(Router::new(), |router, (address, methods)| {
            router.route(address, methods)
        })
        .fallback(|| async { Problem::new(Code::NotFound) })
        // Axum adds `Allow`.
        .method_not_allowed_fallback(|| async { Problem::new(Code::MethodNotAllowed) })
        .layer(CatchPanicLayer::custom(answer_panic))
        .layer(from_fn_with_state(
            state.request_metrics.clone(),
            record_request,
        ))
        // The outermost layer, so that every problem, span and line finds the request's identifier.
        .layer(from_fn(identify_request))
        .with_state(state)
}

/// A panic is a bug: the request fails and the process goes on (ADR-0179, rule 8). `panics.rs`
/// writes where it happened.
fn answer_panic(_: Box<dyn Any + Send>) -> Response {
    tracing::error!("the request panicked");
    Problem::new(Code::InternalError).into_response()
}

#[cfg(test)]
mod tests;
