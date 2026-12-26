//! The two health checks (ADR-0080, RUST-R10).

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use app_core::extract::{ApiJson, ApiQuery, NoParameters};
use app_core::routing::{Route, get_only};
use axum::extract::State;
use axum::http::StatusCode;
use serde::Serialize;
use sqlx::{Connection, PgPool};

use crate::assembly::AppState;

/// Set once, when the process starts to stop: it then asks for no more traffic.
#[derive(Clone, Debug, Default)]
pub(crate) struct ShutdownFlag(Arc<AtomicBool>);

impl ShutdownFlag {
    #[cfg_attr(
        not(test),
        expect(
            dead_code,
            reason = "the stop signal sets it, once the shutdown is ordered"
        )
    )]
    pub(crate) fn begin(&self) {
        self.0.store(true, Ordering::Relaxed);
    }

    fn is_shutting_down(&self) -> bool {
        self.0.load(Ordering::Relaxed)
    }
}

#[derive(Serialize)]
struct Health {
    status: &'static str,
}

pub(crate) fn routes() -> Vec<Route<AppState>> {
    vec![
        ("/healthz", get_only(liveness)),
        ("/readyz", get_only(readiness)),
    ]
}

async fn liveness(_: ApiQuery<NoParameters>) -> ApiJson<Health> {
    ApiJson(Health { status: "ok" })
}

async fn readiness(
    State(state): State<AppState>,
    _: ApiQuery<NoParameters>,
) -> (StatusCode, ApiJson<Health>) {
    let is_ready = !state.shutdown.is_shutting_down()
        && database_answers(&state.database, state.readiness_timeout).await;
    // The body never says why: that would publish the state of the infrastructure.
    if is_ready {
        (StatusCode::OK, ApiJson(Health { status: "ready" }))
    } else {
        let not_ready = Health {
            status: "not_ready",
        };
        (StatusCode::SERVICE_UNAVAILABLE, ApiJson(not_ready))
    }
}

/// Whether the database answers in time, the wait for a connection included.
async fn database_answers(database: &PgPool, timeout: Duration) -> bool {
    let answer = async { database.acquire().await?.ping().await };
    match tokio::time::timeout(timeout, answer).await {
        Ok(Ok(())) => true,
        Ok(Err(_)) => {
            // Not the error: it may carry connection details.
            tracing::warn!("readiness: the database refused");
            false
        }
        Err(_) => {
            tracing::warn!("readiness: the database did not answer in time");
            false
        }
    }
}
