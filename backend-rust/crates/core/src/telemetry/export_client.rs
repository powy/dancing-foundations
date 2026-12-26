//! The HTTP client of the exporters (RUST-D62).

use std::error::Error;
use std::sync::Arc;
use std::time::Duration;

use anyhow::Context;
use axum::body::{Body, to_bytes};
use http_body_util::LengthLimitError;
use hyper_rustls::HttpsConnectorBuilder;
use hyper_util::client::legacy::Client;
use hyper_util::client::legacy::connect::{Connect, HttpConnector};
use hyper_util::rt::TokioExecutor;
use opentelemetry_http::{Bytes, HttpClient, HttpError, Request, Response, ResponseBodyTooLarge};
use opentelemetry_otlp::{OTEL_EXPORTER_OTLP_TIMEOUT, OTEL_EXPORTER_OTLP_TIMEOUT_DEFAULT};
use tokio::runtime::Handle;
use tokio::time::timeout;
use url::Url;

use crate::failure::Failure;

/// The limit of the clients of OpenTelemetry: a collector answers a few bytes.
const LONGEST_ANSWER: usize = 4 * 1024 * 1024;

/// How long one request may take, in the variable of the signal, then in the common one. The SDK
/// uses them to stop trying again, and leaves the request itself to its client. A value that is no
/// number of milliseconds is passed over, as the SDK does.
pub(super) fn request_timeout(
    signal_variable: &str,
    read: impl Fn(&str) -> Option<String>,
) -> Duration {
    [signal_variable, OTEL_EXPORTER_OTLP_TIMEOUT]
        .into_iter()
        .find_map(|variable| read(variable)?.parse().ok())
        .map_or(OTEL_EXPORTER_OTLP_TIMEOUT_DEFAULT, Duration::from_millis)
}

/// The exporters run on threads of their own, outside the runtime that the client needs: each
/// request is a task of that runtime.
#[derive(Debug)]
pub(super) struct ExportClient {
    client: Arc<dyn HttpClient>,
    runtime: Handle,
}

impl ExportClient {
    /// The certificates of the machine are read for an address in https only: an image may have
    /// none.
    #[expect(
        deprecated,
        reason = "`ring` has no post-quantum algorithm; the workspace has one provider (RUST-D57)"
    )]
    pub(super) fn for_address(address: &Url, longest: Duration) -> Result<Self, Failure> {
        let client: Arc<dyn HttpClient> = if address.scheme() == "https" {
            let connector = HttpsConnectorBuilder::new()
                .with_provider_and_native_roots(rustls::crypto::ring::default_provider())
                .context("cannot read the certificates of the machine")?
                .https_only()
                .enable_http1()
                .build();
            Arc::new(LimitedClient::new(connector, longest))
        } else {
            Arc::new(LimitedClient::new(HttpConnector::new(), longest))
        };
        Ok(Self {
            client,
            runtime: Handle::try_current()?,
        })
    }
}

#[async_trait::async_trait]
impl HttpClient for ExportClient {
    async fn send_bytes(&self, request: Request<Bytes>) -> Result<Response<Bytes>, HttpError> {
        let client = Arc::clone(&self.client);
        self.runtime
            .spawn(async move { client.send_bytes(request).await })
            .await?
    }
}

/// hyper's client with a limit on the time and on the size of an answer. The one that
/// `opentelemetry-http` offers turns HTTP/2 on in hyper, and so in our own server.
#[derive(Debug)]
struct LimitedClient<C> {
    client: Client<C, Body>,
    longest: Duration,
}

impl<C: Connect + Clone> LimitedClient<C> {
    fn new(connector: C, longest: Duration) -> Self {
        Self {
            client: Client::builder(TokioExecutor::new()).build(connector),
            longest,
        }
    }
}

#[async_trait::async_trait]
impl<C> HttpClient for LimitedClient<C>
where
    C: Connect + Clone + std::fmt::Debug + Send + Sync + 'static,
{
    async fn send_bytes(&self, request: Request<Bytes>) -> Result<Response<Bytes>, HttpError> {
        timeout(self.longest, async {
            let answer = self.client.request(request.map(Body::from)).await?;
            let (head, body) = answer.into_parts();
            let body = to_bytes(Body::new(body), LONGEST_ANSWER)
                .await
                .map_err(unread_answer)?;
            Ok(Response::from_parts(head, body))
        })
        .await?
    }
}

/// The one error of an answer that the SDK does not try again: the collector has the batch.
fn unread_answer(error: axum::Error) -> HttpError {
    if error
        .source()
        .is_some_and(<dyn Error>::is::<LengthLimitError>)
    {
        Box::new(ResponseBodyTooLarge::new())
    } else {
        error.into()
    }
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use axum::Router;
    use opentelemetry_http::{Bytes, HttpClient, Request, ResponseBodyTooLarge};
    use tokio::net::TcpListener;
    use tokio::time::timeout;
    use url::Url;

    use super::{ExportClient, LONGEST_ANSWER, request_timeout};

    const TRACES: &str = "OTEL_EXPORTER_OTLP_TRACES_TIMEOUT";
    const COMMON: &str = "OTEL_EXPORTER_OTLP_TIMEOUT";

    #[test]
    fn the_timeout_is_that_of_the_signal_then_the_common_one_then_ten_seconds() {
        for (variables, expected) in [
            (vec![(TRACES, "200"), (COMMON, "300")], 200),
            (vec![(COMMON, "300")], 300),
            (vec![(TRACES, "soon"), (COMMON, "300")], 300),
            (vec![(COMMON, "")], 10_000),
            (vec![], 10_000),
        ] {
            let read = |name: &str| {
                let (_, value) = variables.iter().find(|(variable, _)| *variable == name)?;
                Some((*value).to_owned())
            };
            assert_eq!(
                request_timeout(TRACES, read),
                Duration::from_millis(expected),
                "{variables:?}"
            );
        }
    }

    #[tokio::test]
    async fn a_collector_that_never_answers_is_left_after_the_timeout() {
        // It accepts connections, which nothing reads.
        let silent = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = format!("http://{}/v1/traces", silent.local_addr().unwrap());
        let longest = Duration::from_millis(100);
        let client = ExportClient::for_address(&Url::parse(&address).unwrap(), longest).unwrap();
        let request = Request::post(address).body(Bytes::new()).unwrap();

        let answer = timeout(Duration::from_secs(5), client.send_bytes(request)).await;

        answer.unwrap().unwrap_err();
    }

    /// After any other error the SDK sends the batch again, though the collector has it already.
    #[tokio::test]
    async fn an_answer_that_is_too_long_is_an_error_that_is_not_tried_again() {
        let collector = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = format!("http://{}/v1/traces", collector.local_addr().unwrap());
        let routes = Router::new().fallback(|| async { vec![0_u8; LONGEST_ANSWER + 1] });
        tokio::spawn(axum::serve(collector, routes).into_future());
        let longest = Duration::from_secs(5);
        let client = ExportClient::for_address(&Url::parse(&address).unwrap(), longest).unwrap();
        let request = Request::post(address).body(Bytes::new()).unwrap();

        let refusal = client.send_bytes(request).await.unwrap_err();

        assert!(refusal.is::<ResponseBodyTooLarge>(), "{refusal:?}");
    }
}
