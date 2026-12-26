//! Removal of secrets from what the process logs (ADR-0050), by the rules of the reference
//! backend. It is one layer, which sees names only: a secret of the settings is a `SecretString`,
//! and the text of an error is not logged.

use std::sync::LazyLock;

use regex::{Captures, Regex};
use serde_json::Value;

pub(crate) const REDACTED: &str = "[redacted]";

/// A name that holds one of these, in lower case and with `-` read as `_`, is a secret's. To
/// redact too much (`token_count`) costs a field; too little leaks a secret.
const SENSITIVE_NAME_PARTS: [&str; 18] = [
    "password",
    "passwd",
    "passphrase",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "credential",
    "private_key",
    "signature",
    "signed_url",
    "session_id",
    "sessionid",
    "csrf",
    "database_url",
    "dsn",
];

#[expect(
    clippy::expect_used,
    reason = "the pattern is a constant, which every test of this file compiles"
)]
static CREDENTIALS_IN_ADDRESS: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(://[^/\s:@]*:)[^@\s/]+(@)").expect("a valid pattern"));

/// `name=value`, `name: value` and `"name": "value"`, for the names above. The scheme of an
/// `Authorization` value (`Bearer`) goes with the value.
#[expect(
    clippy::expect_used,
    reason = "the pattern is made of constants, and every test of this file compiles it"
)]
static SECRET_PAIR: LazyLock<Regex> = LazyLock::new(|| {
    let names = SENSITIVE_NAME_PARTS.join("|").replace('_', "[_-]?");
    Regex::new(&format!(
        r#"(?i)\b([\w-]{{0,64}}(?:{names})[\w-]{{0,64}}["']?\s*[=:]\s*)["']?(?:(?:bearer|basic|digest)\s+)?[^\s&,;"'}}]+"#
    ))
    .expect("a valid pattern")
});

/// The text without the password of a URL and without the value of a `secret=…` pair.
pub(crate) fn redact_text(text: &str) -> String {
    let text = CREDENTIALS_IN_ADDRESS.replace_all(text, |found: &Captures<'_>| {
        format!("{}{REDACTED}{}", &found[1], &found[2])
    });
    SECRET_PAIR
        .replace_all(&text, |found: &Captures<'_>| {
            format!("{}{REDACTED}", &found[1])
        })
        .into_owned()
}

/// The value of the field `name`: nothing of it is left when the name says it is a secret.
pub(crate) fn redact_field(name: &str, value: impl Into<Value>) -> Value {
    if is_sensitive(name) {
        return REDACTED.into();
    }
    let value = value.into();
    value
        .as_str()
        .map(|text| redact_text(text).into())
        .unwrap_or(value)
}

fn is_sensitive(name: &str) -> bool {
    let name = name.to_ascii_lowercase().replace('-', "_");
    SENSITIVE_NAME_PARTS.iter().any(|part| name.contains(part))
}

#[cfg(test)]
mod tests {
    use super::{REDACTED, redact_field, redact_text};

    const SECRET: &str = "hunter2-marker";

    #[test]
    fn a_field_named_as_a_secret_loses_its_whole_text() {
        for name in [
            "password",
            "new_password",
            "Authorization",
            "session-cookie",
            "reset_token",
            "api-key",
            "APP_DATABASE_URL",
            "sessionId",
        ] {
            assert_eq!(redact_field(name, SECRET), REDACTED, "{name}");
        }
        assert_eq!(redact_field("item_name", "a chair"), "a chair");
    }

    #[test]
    fn a_secret_inside_a_text_is_removed_and_the_rest_is_kept() {
        for (text, expected) in [
            (
                format!("cannot reach postgresql://app:{SECRET}@db/shop now"),
                "cannot reach postgresql://app:[redacted]@db/shop now",
            ),
            (
                format!("cannot reach postgresql://:{SECRET}@db/shop"),
                "cannot reach postgresql://:[redacted]@db/shop",
            ),
            (format!("token={SECRET}&page=2"), "token=[redacted]&page=2"),
            (
                format!("reset_token: {SECRET}, sent"),
                "reset_token: [redacted], sent",
            ),
            (
                format!(r#"{{"password": "{SECRET}", "page": 2}}"#),
                r#"{"password": [redacted]", "page": 2}"#,
            ),
            (
                format!("Authorization: Bearer {SECRET}"),
                "Authorization: [redacted]",
            ),
            (format!("API-KEY={SECRET}"), "API-KEY=[redacted]"),
            (
                "the page 2 of http://localhost:8000/a".to_owned(),
                "the page 2 of http://localhost:8000/a",
            ),
        ] {
            assert_eq!(redact_text(&text), expected);
        }
    }
}
