//! The identifier of a request: the caller's when its format is valid, otherwise a new one
//! (ADR-0050). It is in the `X-Request-ID` header of the response and in every problem.

use axum::extract::Request;
use axum::http::{HeaderName, HeaderValue};
use axum::middleware::Next;
use axum::response::Response;

use crate::ids::new_id;

pub const REQUEST_ID_HEADER: HeaderName = HeaderName::from_static("x-request-id");

tokio::task_local! {
    static CURRENT_REQUEST_ID: String;
}

/// The identifier of the request being answered, none outside one. A task started with
/// `tokio::spawn` does not inherit it.
#[must_use]
pub fn current_request_id() -> Option<String> {
    CURRENT_REQUEST_ID.try_with(Clone::clone).ok()
}

/// The middleware that gives each request its identifier. It goes outside every layer that may
/// answer with a problem.
pub async fn identify_request(request: Request, next: Next) -> Response {
    let received = request.headers().get(REQUEST_ID_HEADER);
    let request_id =
        chosen_request_id(received.map(HeaderValue::as_bytes), || new_id().to_string());
    let mut response = CURRENT_REQUEST_ID
        .scope(request_id.clone(), next.run(request))
        .await;
    if let Ok(value) = HeaderValue::from_str(&request_id) {
        response.headers_mut().insert(REQUEST_ID_HEADER, value);
    }
    response
}

/// The received identifier ends up in every log line: only 8 to 64 letters, digits, `-` and `_`
/// are kept, and anything else is replaced.
fn chosen_request_id(received: Option<&[u8]>, new_request_id: impl FnOnce() -> String) -> String {
    received
        .and_then(|bytes| str::from_utf8(bytes).ok())
        .filter(|text| {
            (8..=64).contains(&text.len())
                && text
                    .bytes()
                    .all(|byte| byte.is_ascii_alphanumeric() || byte == b'_' || byte == b'-')
        })
        .map_or_else(new_request_id, str::to_owned)
}

#[cfg(test)]
mod tests {
    use super::chosen_request_id;

    fn chosen(received: Option<&str>) -> String {
        chosen_request_id(received.map(str::as_bytes), || "new".to_owned())
    }

    #[test]
    fn a_valid_identifier_is_kept() {
        for received in ["abcdEF12", "0199-a_b", &"a".repeat(64)] {
            assert_eq!(chosen(Some(received)), received);
        }
    }

    #[test]
    fn anything_else_is_replaced() {
        for received in [
            "",
            "short12",
            "with space",
            "line\nbreak1",
            "quote\"12",
            "ééééé",
        ] {
            assert_eq!(chosen(Some(received)), "new", "{received}");
        }
        assert_eq!(chosen(Some(&"a".repeat(65))), "new");
        assert_eq!(chosen(None), "new");
    }
}
