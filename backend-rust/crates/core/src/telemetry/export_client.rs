//! The HTTP client of the exporters (RUST-D62).

use std::sync::Arc;

use anyhow::Context;
use hyper_rustls::HttpsConnectorBuilder;
use opentelemetry_http::hyper::HyperClient;
use opentelemetry_http::{Bytes, HttpClient, HttpError, Request, Response};
use tokio::runtime::Handle;
use url::Url;

use super::EXPORT_TIMEOUT;
use crate::failure::Failure;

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
    pub(super) fn for_address(address: &Url) -> Result<Self, Failure> {
        let client: Arc<dyn HttpClient> = if address.scheme() == "https" {
            let connector = HttpsConnectorBuilder::new()
                .with_provider_and_native_roots(rustls::crypto::ring::default_provider())
                .context("cannot read the certificates of the machine")?
                .https_only()
                .enable_http1()
                .build();
            Arc::new(HyperClient::new(connector, EXPORT_TIMEOUT, None))
        } else {
            Arc::new(HyperClient::with_default_connector(EXPORT_TIMEOUT, None))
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
