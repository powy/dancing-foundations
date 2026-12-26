mod rust_r15 {
    use std::collections::BTreeMap;

    use axum::body::to_bytes;
    use axum::http::HeaderValue;
    use axum::http::header::{ALLOW, CONTENT_TYPE};
    use axum::response::IntoResponse;
    use serde_json::{Value, json};

    use crate::problems::{Code, FieldCode, FieldError, Problem, Segment};

    const REGISTRY: &str = include_str!("../../../../../contract/problem-codes.json");

    async fn body_of(problem: Problem) -> Value {
        let body = to_bytes(problem.into_response().into_body(), usize::MAX)
            .await
            .unwrap();
        serde_json::from_slice(&body).unwrap()
    }

    /// The entry of an error whose field has this name.
    async fn entry_for(name: &str) -> Value {
        let field = FieldError::new(
            "body",
            vec![Segment::Name(name.to_owned())],
            FieldCode::Invalid,
        );
        body_of(Problem::new(Code::ValidationFailed).with_errors(vec![field])).await["errors"][0]
            .clone()
    }

    #[tokio::test]
    async fn each_code_of_the_contract_is_answered_as_the_contract_describes_it() {
        let registry: Value = serde_json::from_str(REGISTRY).unwrap();
        let mut answered = BTreeMap::new();
        for code in Code::samples() {
            let status = code.status().as_u16();
            let body = body_of(Problem::new(code)).await;
            assert_eq!(body["status"], status);
            let name = body["code"].as_str().unwrap().to_owned();
            let params: Vec<_> = body["params"]
                .as_object()
                .unwrap()
                .keys()
                .cloned()
                .collect();
            answered.insert(
                name,
                json!([body["status"], body["title"], body["type"], params]),
            );
        }

        let described: BTreeMap<_, _> = registry["codes"]
            .as_object()
            .unwrap()
            .iter()
            .map(|(name, entry)| {
                let params: Vec<_> = entry["params"]["properties"]
                    .as_object()
                    .unwrap()
                    .keys()
                    .collect();
                (
                    name.clone(),
                    json!([entry["status"], entry["title"], entry["type"], params]),
                )
            })
            .collect();
        assert_eq!(answered, described);
    }

    #[tokio::test]
    async fn each_field_code_of_the_contract_is_written_with_its_parameters() {
        let registry: Value = serde_json::from_str(REGISTRY).unwrap();
        let errors = FieldCode::samples()
            .into_iter()
            .map(|code| FieldError::new("body", Vec::new(), code))
            .collect();
        let body = body_of(Problem::new(Code::ValidationFailed).with_errors(errors)).await;

        let written: BTreeMap<_, _> = body["errors"]
            .as_array()
            .unwrap()
            .iter()
            .map(|entry| {
                (
                    entry["code"].as_str().unwrap().to_owned(),
                    entry["params"].clone(),
                )
            })
            .collect();
        let described: BTreeMap<_, _> = registry["field_codes"]
            .as_object()
            .unwrap()
            .iter()
            .map(|(name, entry)| {
                let names = entry["params"]["properties"].as_object().unwrap().keys();
                (
                    name.clone(),
                    names
                        .map(|name| (name.clone(), json!(1)))
                        .collect::<Value>(),
                )
            })
            .collect();
        assert_eq!(written, described);
    }

    #[tokio::test]
    async fn a_problem_has_the_members_of_the_contract_and_keeps_its_headers() {
        let field = FieldError::new(
            "body",
            vec![
                Segment::Name("items".to_owned()),
                Segment::Position(2),
                Segment::Name("name".to_owned()),
            ],
            FieldCode::StringTooLong { max_length: 200 },
        );
        let response = Problem::new(Code::ValidationFailed)
            .with_errors(vec![field])
            .with_header(ALLOW, HeaderValue::from_static("GET"))
            .into_response();

        assert_eq!(response.status(), 422);
        assert_eq!(response.headers()[CONTENT_TYPE], "application/problem+json");
        assert_eq!(response.headers()[ALLOW], "GET");
        let body = to_bytes(response.into_body(), usize::MAX).await.unwrap();
        assert_eq!(
            serde_json::from_slice::<Value>(&body).unwrap(),
            json!({
                "type": "/problems/validation-failed",
                "title": "Validation failed",
                "status": 422,
                "code": "validation_failed",
                "params": {},
                "errors": [{
                    "location": ["body", "items", 2, "name"],
                    "code": "string_too_long",
                    "params": {"max_length": 200},
                }],
                // No request is being answered here.
                "request_id": null,
            })
        );
    }

    #[tokio::test]
    async fn a_name_that_is_not_shaped_like_a_field_is_hidden() {
        let longest = "a".repeat(64);
        for name in ["title", "first_name", "max-items2", &longest] {
            assert_eq!(entry_for(name).await["location"], json!(["body", name]));
        }
        let too_long = "a".repeat(65);
        for name in ["", "my secret", "é", "a\n", "<b>", &too_long] {
            assert_eq!(
                entry_for(name).await["location"],
                json!(["body", "*"]),
                "{name}"
            );
        }
    }
}
