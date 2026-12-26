//! The answers of the whole assembly, called in process (ADR-0180). The database is the one of
//! `mise run services:test`; nothing is written to it.

use std::time::Duration;

use app_core::database::create_pool;
use app_core::extract::{ApiQuery, NoParameters};
use app_core::failure::Failure;
use app_core::request_trace::RequestMetrics;
use app_core::routing::{Route, get_only};
use app_core::settings::settings_from;
use app_core::variables::Variables;
use axum::Router;
use axum::body::{Body, to_bytes};
use axum::http::{HeaderMap, Method, Request, StatusCode};
use opentelemetry::metrics::MeterProvider;
use opentelemetry_sdk::metrics::SdkMeterProvider;
use serde_json::{Value, json};
use tower::ServiceExt;

use super::{AppState, assemble, routes};
use crate::health::ShutdownFlag;

/// Nothing listens there: no process is given the port 1.
const NO_DATABASE: &str = "postgresql://user@127.0.0.1:1/none";

#[expect(
    clippy::disallowed_methods,
    reason = "the address of the test server is no setting of the program"
)]
fn test_database() -> String {
    std::env::var("TEST_DATABASE_URL").expect("run the tests with `mise run test:rust`")
}

fn state_with(database_url: &str) -> AppState {
    let variables = Variables::from([("APP_DATABASE_URL".to_owned(), database_url.into())]);
    AppState {
        database: create_pool(&settings_from(&variables).unwrap().database).unwrap(),
        readiness_timeout: Duration::from_millis(500),
        // Nothing reads these measures.
        request_metrics: RequestMetrics::new(&SdkMeterProvider::default().meter("test")),
        shutdown: ShutdownFlag::default(),
    }
}

fn router() -> Router {
    assemble(routes(), state_with(NO_DATABASE))
}

fn get(address: &str) -> Request<Body> {
    Request::get(address).body(Body::empty()).unwrap()
}

async fn answer(router: Router, request: Request<Body>) -> (StatusCode, HeaderMap, String) {
    let response = router.oneshot(request).await.unwrap();
    let (parts, body) = response.into_parts();
    let body = to_bytes(body, usize::MAX).await.unwrap();
    (
        parts.status,
        parts.headers,
        String::from_utf8(body.to_vec()).unwrap(),
    )
}

/// The answer, which must be a problem with the request's identifier in its body and its header.
async fn problem(router: Router, request: Request<Body>) -> (HeaderMap, Value) {
    let shown = format!("{} {}", request.method(), request.uri());
    let is_head = request.method() == Method::HEAD;
    let (status, headers, text) = answer(router, request).await;
    assert_eq!(
        headers["content-type"], "application/problem+json",
        "{shown}"
    );
    let body: Value = if is_head {
        // An answer to `HEAD` has no body.
        assert_eq!(text, "", "{shown}");
        json!({"status": status.as_u16()})
    } else {
        let body: Value = serde_json::from_str(&text).unwrap();
        assert_eq!(
            body["request_id"],
            headers["x-request-id"].to_str().unwrap(),
            "{shown}"
        );
        body
    };
    assert_eq!(body["status"], status.as_u16(), "{shown}");
    (headers, body)
}

/// What a caller sends, or an error says, and nothing may repeat: no answer, line, span or measure.
const MARKER: &str = "marker-7c1f";

async fn fails(_: ApiQuery<NoParameters>) -> Result<(), Failure> {
    Err(std::io::Error::other(MARKER))?
}

async fn panics(_: ApiQuery<NoParameters>) {
    panic!("{MARKER}")
}

fn routes_with_faults() -> Vec<Route<AppState>> {
    let mut routes = routes();
    routes.push(("/fails", get_only(fails)));
    routes.push(("/panics", get_only(panics)));
    routes
}

mod rust_r25;

mod rust_r10 {
    use tokio::net::TcpListener;

    use super::*;

    async fn readiness(state: AppState) -> (u16, Value) {
        let (status, _, body) = answer(assemble(routes(), state), get("/readyz")).await;
        (status.as_u16(), serde_json::from_str(&body).unwrap())
    }

    #[tokio::test]
    async fn the_process_is_alive_whatever_the_database_does() {
        let (status, headers, body) = answer(router(), get("/healthz")).await;

        assert_eq!(
            (status.as_u16(), body.as_str()),
            (200, r#"{"status":"ok"}"#)
        );
        assert_eq!(headers["content-type"], "application/json");
        assert_eq!(headers["x-request-id"].len(), 36);
    }

    #[tokio::test]
    async fn the_process_is_ready_while_the_database_answers() {
        let state = state_with(&test_database());

        assert_eq!(readiness(state).await, (200, json!({"status": "ready"})));
    }

    #[tokio::test]
    async fn the_process_is_not_ready_when_the_database_refuses() {
        let state = state_with(NO_DATABASE);

        assert_eq!(
            readiness(state).await,
            (503, json!({"status": "not_ready"}))
        );
    }

    #[tokio::test]
    async fn a_database_that_never_answers_does_not_hold_the_probe() {
        // The system accepts the connection; nobody reads it.
        let silent = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = silent.local_addr().unwrap().port();
        let state = state_with(&format!("postgresql://user@127.0.0.1:{port}/none"));

        let answered = tokio::time::timeout(Duration::from_secs(3), readiness(state)).await;

        assert_eq!(answered.unwrap(), (503, json!({"status": "not_ready"})));
    }

    #[tokio::test]
    async fn the_process_is_not_ready_once_it_stops() {
        let state = state_with(&test_database());
        state.shutdown.begin();

        assert_eq!(
            readiness(state).await,
            (503, json!({"status": "not_ready"}))
        );
    }
}

mod rust_r15 {
    use super::*;

    fn router_with_faults() -> Router {
        assemble(routes_with_faults(), state_with(NO_DATABASE))
    }

    #[tokio::test]
    async fn each_route_refuses_the_methods_it_does_not_take_with_a_problem() {
        for (address, _) in routes() {
            for method in [
                "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "PURGE",
            ] {
                let request = Request::builder()
                    .method(method)
                    .uri(address)
                    .body(Body::from(MARKER))
                    .unwrap();
                let (headers, body) = problem(router(), request).await;

                assert_eq!(body["status"], 405, "{method} {address}");
                assert_eq!(headers["allow"], "GET", "{method} {address}");
                if method != "HEAD" {
                    assert_eq!(body["code"], "method_not_allowed", "{method} {address}");
                }
            }
        }
    }

    /// `get_only` answers for itself; a route written with Axum's own function counts on the
    /// fallback of the router.
    #[tokio::test]
    async fn a_route_with_no_refusal_of_its_own_refuses_a_method_with_a_problem() {
        let plain = vec![("/plain", axum::routing::get(fails))];
        let request = Request::post("/plain").body(Body::from(MARKER)).unwrap();

        let router = assemble(plain, state_with(NO_DATABASE));
        let (headers, body) = problem(router, request).await;

        assert_eq!(body["code"], "method_not_allowed");
        assert_eq!(headers["allow"], "GET,HEAD");
    }

    #[tokio::test]
    async fn each_route_refuses_a_query_parameter_it_does_not_know() {
        for (address, _) in routes() {
            let request = get(&format!("{address}?unknown={MARKER}"));
            let (_, body) = problem(router(), request).await;

            assert_eq!(
                (&body["code"], &body["errors"]),
                (
                    &json!("validation_failed"),
                    &json!([{"location": ["query", "unknown"], "code": "unknown_parameter", "params": {}}])
                ),
                "{address}"
            );
        }
    }

    #[tokio::test]
    async fn an_address_no_route_takes_is_not_found_whatever_the_method() {
        for address in ["/", "/healthz/", "//healthz", "/api/does-not-exist", "/%ff"] {
            for method in ["GET", "HEAD", "POST", "PURGE"] {
                // With the proof of origin of CONF-SESSION-003: the contract refuses an unsafe
                // method without it before it looks for a route.
                let request = Request::builder()
                    .method(method)
                    .uri(address)
                    .header("host", "localhost")
                    .header("origin", "http://localhost")
                    .header("x-csrf-protection", "1")
                    .body(Body::empty())
                    .unwrap();
                let (_, body) = problem(router(), request).await;

                assert_eq!(body["status"], 404, "{method} {address}");
                if method != "HEAD" {
                    assert_eq!(body["code"], "not_found", "{method} {address}");
                }
            }
        }
    }

    #[tokio::test]
    async fn a_failure_and_a_panic_are_answered_with_the_same_problem_and_no_detail() {
        for address in ["/fails", "/panics"] {
            let mut request = get(address);
            request
                .headers_mut()
                .insert("x-request-id", "caller-0001".parse().unwrap());
            let (_, body) = problem(router_with_faults(), request).await;

            assert_eq!(
                body,
                json!({
                    "type": "/problems/internal-error",
                    "title": "Internal error",
                    "status": 500,
                    "code": "internal_error",
                    "params": {},
                    "errors": [],
                    "request_id": "caller-0001",
                }),
                "{address}"
            );
        }
    }

    #[tokio::test]
    async fn nothing_a_caller_sends_is_in_a_refusal() {
        // Spaces: neither a valid identifier nor the name of a field.
        let sent = format!("{MARKER} sent");
        let encoded = sent.replace(' ', "%20");
        for (method, address) in [
            ("GET", format!("/{encoded}")),
            ("GET", format!("/healthz?{encoded}={encoded}")),
            ("GET", format!("/healthz?unknown={encoded}")),
            ("POST", format!("/healthz?{encoded}")),
            (MARKER, "/healthz".to_owned()),
            ("GET", format!("/fails#{MARKER}")),
        ] {
            let request = Request::builder()
                .method(method)
                .uri(&address)
                .header("x-request-id", &sent)
                .header("content-type", &sent)
                .header("accept", &sent)
                .body(Body::from(sent.clone()))
                .unwrap();
            let (status, headers, body) = answer(router_with_faults(), request).await;

            assert!(status.is_client_error() || status.is_server_error());
            let shown = format!("{headers:?} {body}");
            assert!(!shown.contains(MARKER), "{method} {address}: {shown}");
        }
    }

    #[tokio::test]
    async fn a_request_with_no_identifier_gets_one_of_its_own() {
        let (first, _) = problem(router(), get("/")).await;
        let (second, _) = problem(router(), get("/")).await;

        assert_eq!(first["x-request-id"].len(), 36);
        assert_ne!(first["x-request-id"], second["x-request-id"]);
    }
}
