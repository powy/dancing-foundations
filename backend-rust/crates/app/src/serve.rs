//! The `serve` command: the process that answers HTTP requests.

use anyhow::Context;
use app_core::database::{create_pool, measure_pool};
use app_core::failure::Failure;
use app_core::request_trace::RequestMetrics;
use app_core::settings::load_settings;
use app_core::telemetry::start_telemetry;
use tokio::net::TcpListener;

use crate::assembly::{AppState, assemble, routes};
use crate::health::ShutdownFlag;

/// Serves until the process is stopped.
///
/// # Errors
///
/// A setting is invalid, or the address cannot be listened on: the process does not start.
pub(crate) async fn serve() -> Result<(), Failure> {
    let settings = load_settings()?;
    let telemetry = start_telemetry(&settings.telemetry)?;
    let meter = telemetry.meter();
    let database = create_pool(&settings.database)?;
    measure_pool(&meter, &database);
    let state = AppState {
        database,
        readiness_timeout: settings.database.readiness_timeout,
        request_metrics: RequestMetrics::new(&meter),
        shutdown: ShutdownFlag::default(),
    };
    let address = (settings.server.host.as_str(), settings.server.port);
    let listener = TcpListener::bind(address)
        .await
        .context("cannot listen on APP_HOST and APP_PORT")?;
    axum::serve(listener, assemble(routes(), state)).await?;
    Ok(())
}
