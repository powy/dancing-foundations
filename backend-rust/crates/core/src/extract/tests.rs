//! The refusals of a request's shape, on a route made for it: no route of the application reads a
//! body or a parameter yet.

mod rust_r15 {
    use axum::Router;
    use axum::body::{Body, to_bytes};
    use axum::extract::DefaultBodyLimit;
    use axum::http::Request;
    use axum::http::header::CONTENT_TYPE;
    use axum::response::IntoResponse;
    use axum::routing::post;
    use serde::ser::Error;
    use serde::{Deserialize, Serialize, Serializer};
    use serde_json::{Value, json};
    use tower::ServiceExt;
    use uuid::Uuid;

    use crate::extract::{ApiJson, ApiPath, ApiQuery};

    const ID: &str = "0199f3a0-0000-7000-8000-000000000001";
    /// What a caller sends and must never read back.
    const MARKER: &str = "marker-7c1f";
    const BODY_LIMIT: usize = 200;

    #[derive(Deserialize)]
    #[serde(rename_all = "snake_case")]
    enum Color {
        Red,
    }

    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Part {
        name: String,
        count: u8,
    }

    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Order {
        title: String,
        #[serde(default)]
        parts: Vec<Part>,
        color: Option<Color>,
        owner: Option<Uuid>,
    }

    #[derive(Deserialize)]
    struct Address {
        id: Uuid,
        position: u32,
    }

    #[derive(Deserialize)]
    struct Options {
        limit: Option<u32>,
        color: Option<Color>,
        ratio: Option<f64>,
        exact: Option<bool>,
    }

    /// Answers what it read, so a test sees that the values arrived.
    async fn read_everything(
        ApiPath(address): ApiPath<Address>,
        ApiQuery(options): ApiQuery<Options>,
        ApiJson(order): ApiJson<Order>,
    ) -> String {
        let parts: Vec<_> = order
            .parts
            .iter()
            .map(|part| format!("{}x{}", part.count, part.name))
            .collect();
        format!(
            "{} {} {:?} {} {:?} {:?} {} {parts:?} {} {:?}",
            address.id,
            address.position,
            options.limit,
            matches!(options.color, Some(Color::Red)),
            options.ratio,
            options.exact,
            order.title,
            matches!(order.color, Some(Color::Red)),
            order.owner,
        )
    }

    async fn send(
        address: &str,
        content_type: Option<&str>,
        body: impl Into<Body>,
    ) -> (u16, String) {
        let router = Router::new()
            .route("/orders/{id}/{position}", post(read_everything))
            .layer(DefaultBodyLimit::max(BODY_LIMIT));
        let mut request = Request::post(address);
        if let Some(content_type) = content_type {
            request = request.header(CONTENT_TYPE, content_type);
        }
        let response = router
            .oneshot(request.body(body.into()).unwrap())
            .await
            .unwrap();
        let status = response.status().as_u16();
        if status != 200 {
            assert_eq!(response.headers()[CONTENT_TYPE], "application/problem+json");
        }
        let body = to_bytes(response.into_body(), usize::MAX).await.unwrap();
        (status, String::from_utf8(body.to_vec()).unwrap())
    }

    /// The status, the code and the fields in error of a refusal, which must not quote the marker.
    async fn refusal(address: &str, content_type: Option<&str>, body: &str) -> Value {
        let (status, text) = send(address, content_type, body.to_owned()).await;
        assert!(!text.contains(MARKER), "{text}");
        let problem: Value = serde_json::from_str(&text).unwrap();
        let errors: Vec<_> = problem["errors"]
            .as_array()
            .unwrap()
            .iter()
            .map(|entry| json!([entry["location"], entry["code"]]))
            .collect();
        json!([status, problem["code"], errors])
    }

    async fn body_refusal(body: &str) -> Value {
        refusal(&format!("/orders/{ID}/1"), Some("application/json"), body).await
    }

    async fn address_refusal(address: &str) -> Value {
        refusal(address, Some("application/json"), r#"{"title": "a"}"#).await
    }

    #[tokio::test]
    async fn a_request_of_the_right_shape_is_read() {
        let body = json!({
            "title": "Chairs",
            "parts": [{"name": "leg", "count": 4}],
            "color": "red",
            "owner": ID,
        })
        .to_string();
        let address = format!("/orders/{ID}/7?limit=20&color=red&ratio=0.5&exact=true");
        // A request that names no media type is read as JSON (CONF-ERR-008).
        for content_type in [
            None,
            Some("application/json"),
            Some("Application/JSON; charset=utf-8"),
            Some("application/merge-patch+json"),
        ] {
            let answer = send(&address, content_type, body.clone()).await;
            let read = format!(
                r#"{ID} 7 Some(20) true Some(0.5) Some(true) Chairs ["4xleg"] true Some({ID})"#
            );
            assert_eq!(answer, (200, read), "{content_type:?}");
        }
    }

    #[tokio::test]
    async fn the_last_of_a_repeated_field_is_read() {
        let body = r#"{"title": "first", "title": "last"}"#;

        let (status, read) = send(&format!("/orders/{ID}/1"), None, body).await;

        assert_eq!(status, 200, "{read}");
        assert!(read.contains(" last "), "{read}");
    }

    #[tokio::test]
    async fn a_body_that_is_not_json_is_malformed() {
        let expected = json!([400, "malformed_json", [[["body"], "invalid_json"]]]);
        for body in [
            "marker-7c1f",
            r#"{"title": "marker-7c1f""#,
            r#"{"title": "a"} marker-7c1f"#,
            // The first fault serde meets is one of shape, but this is not JSON.
            r#"{"title": 1, marker-7c1f"#,
            &"[".repeat(150),
        ] {
            assert_eq!(body_refusal(body).await, expected, "{body}");
        }
        // Not UTF-8, alone and after a fault of shape.
        for not_text in [&b"\"\xff\""[..], b"{\"title\": 1, \"extra\": \"\xff\"}"] {
            let (status, text) = send(&format!("/orders/{ID}/1"), None, not_text).await;
            assert_eq!(status, 400, "{text}");
            assert!(text.contains(r#""code":"malformed_json""#), "{text}");
        }
    }

    #[tokio::test]
    async fn a_fault_of_shape_names_its_field() {
        for (body, location, code) in [
            (r#"{"title": 71}"#, json!(["body", "title"]), "invalid_type"),
            (r#""marker-7c1f""#, json!(["body"]), "invalid_type"),
            // The values of an object without their names.
            (
                r#"["marker-7c1f", [], null, null]"#,
                json!(["body"]),
                "invalid_type",
            ),
            (
                r#"{"title": "a", "parts": [["marker-7c1f", 4]]}"#,
                json!(["body", "parts", 0]),
                "invalid_type",
            ),
            ("{}", json!(["body", "title"]), "required"),
            ("", json!(["body"]), "required"),
            (
                r#"{"title": "a", "extra": "marker-7c1f"}"#,
                json!(["body", "extra"]),
                "unknown_field",
            ),
            (
                r#"{"title": "a", "marker-7c1f !": 1}"#,
                json!(["body", "*"]),
                "unknown_field",
            ),
            (
                r#"{"title": "a", "parts": [{"name": "b", "count": 1}, {"name": "b", "count": "marker-7c1f"}]}"#,
                json!(["body", "parts", 1, "count"]),
                "invalid_type",
            ),
            (
                r#"{"title": "a", "parts": [{"name": "b"}]}"#,
                json!(["body", "parts", 0, "count"]),
                "required",
            ),
            (
                r#"{"title": "a", "parts": [{"name": "b", "count": 1, "extra": 1}]}"#,
                json!(["body", "parts", 0, "extra"]),
                "unknown_field",
            ),
            (
                r#"{"title": "a", "color": "marker-7c1f"}"#,
                json!(["body", "color"]),
                "invalid_choice",
            ),
            (
                r#"{"title": "a", "owner": "marker-7c1f"}"#,
                json!(["body", "owner"]),
                "invalid_format",
            ),
            // The range of a Rust type is no constraint the route declares: no limit is named.
            (
                r#"{"title": "a", "parts": [{"name": "b", "count": 71717}]}"#,
                json!(["body", "parts", 0, "count"]),
                "invalid",
            ),
        ] {
            let expected = json!([422, "validation_failed", [[location, code]]]);
            assert_eq!(body_refusal(body).await, expected, "{body}");
        }
    }

    #[tokio::test]
    async fn a_body_of_another_media_type_is_refused_before_it_is_read() {
        let address = format!("/orders/{ID}/1");
        for content_type in [
            "text/plain",
            "application/x-www-form-urlencoded",
            "marker-7c1f",
        ] {
            // Over the limit: were it read, it would be too large.
            for body in [MARKER, &MARKER.repeat(BODY_LIMIT)] {
                let refused = refusal(&address, Some(content_type), body).await;
                assert_eq!(refused, json!([415, "unsupported_media_type", []]));
            }
        }
    }

    #[tokio::test]
    async fn the_media_type_of_no_body_is_not_looked_at() {
        let refused = refusal(&format!("/orders/{ID}/1"), Some("text/plain"), "").await;

        assert_eq!(
            refused,
            json!([422, "validation_failed", [[["body"], "required"]]])
        );
    }

    #[tokio::test]
    async fn a_body_over_the_limit_is_too_large() {
        let body = format!(r#"{{"title": "{}"}}"#, MARKER.repeat(BODY_LIMIT / 4));

        assert_eq!(
            body_refusal(&body).await,
            json!([413, "payload_too_large", []])
        );
    }

    #[tokio::test]
    async fn every_unknown_query_parameter_is_an_entry() {
        let address =
            format!("/orders/{ID}/1?two=marker-7c1f&limit=1&one=2&two=3&marker%20-7c1f=1");

        assert_eq!(
            address_refusal(&address).await,
            json!([
                422,
                "validation_failed",
                [
                    [["query", "two"], "unknown_parameter"],
                    [["query", "one"], "unknown_parameter"],
                    [["query", "*"], "unknown_parameter"],
                ]
            ])
        );
    }

    #[tokio::test]
    async fn a_parameter_of_the_wrong_shape_names_itself() {
        for (address, location, code) in [
            (
                format!("/orders/{ID}/1?limit=marker-7c1f"),
                ["query", "limit"],
                "invalid_type",
            ),
            (
                format!("/orders/{ID}/1?color=marker-7c1f"),
                ["query", "color"],
                "invalid_choice",
            ),
            (
                format!("/orders/{ID}/1?limit="),
                ["query", "limit"],
                "invalid_type",
            ),
            (
                format!("/orders/{ID}/1?ratio="),
                ["query", "ratio"],
                "invalid_type",
            ),
            (
                format!("/orders/{ID}/1?ratio=marker-7c1f"),
                ["query", "ratio"],
                "invalid_type",
            ),
            (
                format!("/orders/{ID}/1?exact=marker-7c1f"),
                ["query", "exact"],
                "invalid_type",
            ),
            (
                format!("/orders/{ID}/marker-7c1f"),
                ["path", "position"],
                "invalid_type",
            ),
            (
                "/orders/marker-7c1f/1".to_owned(),
                ["path", "id"],
                "invalid_format",
            ),
            ("/orders/%ff/1".to_owned(), ["path", "id"], "invalid_format"),
        ] {
            let expected = json!([422, "validation_failed", [[location, code]]]);
            assert_eq!(address_refusal(&address).await, expected, "{address}");
        }
    }

    /// A text with a rule of its own.
    #[derive(Deserialize)]
    #[serde(try_from = "String")]
    struct Short;

    impl TryFrom<String> for Short {
        type Error = String;

        fn try_from(text: String) -> Result<Self, String> {
            if text.len() < 5 { Ok(Self) } else { Err(text) }
        }
    }

    #[derive(Deserialize)]
    struct Shelf {
        #[serde(rename = "color")]
        _color: Color,
        #[serde(rename = "label")]
        _label: Short,
    }

    #[tokio::test]
    async fn a_parameter_of_an_address_that_its_type_refuses_is_the_callers_fault() {
        for (route, address, expected) in [
            ("/{color}/{label}", "/red/abc", None),
            (
                "/{color}/{label}",
                "/marker-7c1f/abc",
                Some((
                    422,
                    json!([{"location": ["path"], "code": "invalid_choice", "params": {}}]),
                )),
            ),
            (
                "/{color}/{label}",
                "/red/marker-7c1f",
                Some((
                    422,
                    json!([{"location": ["path"], "code": "invalid", "params": {}}]),
                )),
            ),
            // The address of the route has no `label`: a bug, not a fault of the caller.
            ("/{color}/{other}", "/red/abc", Some((500, json!([])))),
        ] {
            let router = Router::new().route(route, post(async |_: ApiPath<Shelf>| "read"));
            let request = Request::post(address).body(Body::empty()).unwrap();
            let response = router.oneshot(request).await.unwrap();
            let status = response.status().as_u16();
            let body = to_bytes(response.into_body(), usize::MAX).await.unwrap();
            let text = String::from_utf8(body.to_vec()).unwrap();

            let Some((expected_status, errors)) = expected else {
                assert_eq!((status, text.as_str()), (200, "read"));
                continue;
            };
            assert!(!text.contains(MARKER), "{text}");
            let problem: Value = serde_json::from_str(&text).unwrap();
            assert_eq!((status, &problem["errors"]), (expected_status, &errors));
        }
    }

    struct Unwritable;

    impl Serialize for Unwritable {
        fn serialize<S: Serializer>(&self, _: S) -> Result<S::Ok, S::Error> {
            Err(S::Error::custom(MARKER))
        }
    }

    #[tokio::test]
    async fn an_answer_that_cannot_be_written_is_a_failure_with_no_detail() {
        let response = ApiJson(Unwritable).into_response();

        assert_eq!(response.status(), 500);
        assert_eq!(response.headers()[CONTENT_TYPE], "application/problem+json");
        let body = to_bytes(response.into_body(), usize::MAX).await.unwrap();
        let problem: Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(problem["code"], "internal_error");
        assert_eq!(problem["errors"], json!([]));
        assert!(!problem.to_string().contains(MARKER));
    }
}
