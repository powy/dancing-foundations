//! Reading typed values from environment variables, by the rules of `contract/settings.md`: a
//! variable that is set and invalid is refused by its name, and its value is never shown.

use std::collections::HashMap;
use std::ffi::OsString;
use std::fmt::{self, Display};
use std::ops::{RangeBounds, RangeInclusive};
use std::str::FromStr;
use std::time::Duration;

use secrecy::SecretString;

/// The environment of a process, or the one a test makes up.
pub type Variables = HashMap<String, OsString>;

/// A variable that stops the process at start. It has no place for the refused value, which may
/// be a secret.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct InvalidVariable {
    pub name: String,
    /// What is asked of the value: it completes the sentence "`name` must …".
    pub requirement: String,
}

impl InvalidVariable {
    pub(crate) fn new(name: impl Into<String>, requirement: impl Into<String>) -> Self {
        Self {
            name: name.into(),
            requirement: requirement.into(),
        }
    }
}

impl Display for InvalidVariable {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(formatter, "{} must {}", self.name, self.requirement)
    }
}

impl std::error::Error for InvalidVariable {}

pub(crate) const BOOLEAN_REQUIREMENT: &str = "be true, false, 1 or 0";

/// Nothing else is a boolean: no `yes`, no `on`.
pub(crate) fn parse_boolean(text: &str) -> Option<bool> {
    match text.to_ascii_lowercase().as_str() {
        "true" | "1" => Some(true),
        "false" | "0" => Some(false),
        _ => None,
    }
}

/// The text of a variable, or none when it is not set.
pub(crate) fn text_of<'v>(
    variables: &'v Variables,
    name: &str,
) -> Result<Option<&'v str>, InvalidVariable> {
    variables
        .get(name)
        .map(|value| {
            value
                .to_str()
                .ok_or_else(|| InvalidVariable::new(name, "be UTF-8 text"))
        })
        .transpose()
}

/// Reads each variable with its default, both written as `contract/settings.md` writes them: a
/// default is parsed as a value is. Each method is named after a type of that file.
pub(crate) struct Reader<'v> {
    variables: &'v Variables,
    /// The name, type and default of each variable read, which a test compares with the contract.
    pub(crate) read: Vec<[&'static str; 3]>,
}

impl<'v> Reader<'v> {
    pub(crate) fn new(variables: &'v Variables) -> Self {
        Self {
            variables,
            read: Vec::new(),
        }
    }

    pub(crate) fn variables(&self) -> &'v Variables {
        self.variables
    }

    /// A variable that has a default.
    pub(crate) fn parsed<T>(
        &mut self,
        kind: &'static str,
        name: &'static str,
        default: &'static str,
        requirement: impl Into<String>,
        parse: impl FnOnce(&str) -> Option<T>,
    ) -> Result<T, InvalidVariable> {
        self.read.push([name, kind, default]);
        let text = self.set_text(name)?.unwrap_or(default);
        parse(text).ok_or_else(|| InvalidVariable::new(name, requirement))
    }

    /// A variable that is unset by default.
    pub(crate) fn optional<T>(
        &mut self,
        kind: &'static str,
        name: &'static str,
        requirement: impl Into<String>,
        parse: impl FnOnce(&str) -> Option<T>,
    ) -> Result<Option<T>, InvalidVariable> {
        self.read.push([name, kind, "none"]);
        self.set_text(name)?
            .map(|text| parse(text).ok_or_else(|| InvalidVariable::new(name, requirement)))
            .transpose()
    }

    /// OpenTelemetry's own variables follow its specification: an empty one is unset.
    fn set_text(&self, name: &str) -> Result<Option<&'v str>, InvalidVariable> {
        let text = text_of(self.variables, name)?;
        Ok(if name.starts_with("OTEL_") {
            text.map(str::trim).filter(|text| !text.is_empty())
        } else {
            text
        })
    }

    pub(crate) fn boolean(
        &mut self,
        name: &'static str,
        default: &'static str,
    ) -> Result<bool, InvalidVariable> {
        self.parsed("boolean", name, default, BOOLEAN_REQUIREMENT, parse_boolean)
    }

    pub(crate) fn integer<T: FromStr + PartialOrd + Display>(
        &mut self,
        name: &'static str,
        default: &'static str,
        allowed: RangeInclusive<T>,
    ) -> Result<T, InvalidVariable> {
        let requirement = format!(
            "be a whole number from {} to {}",
            allowed.start(),
            allowed.end()
        );
        self.parsed("integer", name, default, requirement, |text| {
            text.parse().ok().filter(|number| allowed.contains(number))
        })
    }

    pub(crate) fn whole_seconds(
        &mut self,
        name: &'static str,
        default: &'static str,
        allowed: RangeInclusive<u32>,
    ) -> Result<Duration, InvalidVariable> {
        self.integer(name, default, allowed)
            .map(|seconds| Duration::from_secs(seconds.into()))
    }

    /// Seconds with decimals; `requirement` says in words what `allowed` holds.
    pub(crate) fn seconds(
        &mut self,
        name: &'static str,
        default: &'static str,
        allowed: impl RangeBounds<f64>,
        requirement: &str,
    ) -> Result<Duration, InvalidVariable> {
        self.parsed("number", name, default, requirement, |text| {
            let seconds = text
                .parse()
                .ok()
                .filter(|number| allowed.contains(number))?;
            let duration = Duration::try_from_secs_f64(seconds).ok()?;
            // A number so small that no time is left is not what was written.
            (seconds == 0.0 || !duration.is_zero()).then_some(duration)
        })
    }

    pub(crate) fn choice<T: Copy>(
        &mut self,
        name: &'static str,
        default: &'static str,
        words: &[(&str, T)],
    ) -> Result<T, InvalidVariable> {
        let known: Vec<_> = words.iter().map(|(word, _)| *word).collect();
        let requirement = format!("be one of {}", known.join(", "));
        self.parsed("enum", name, default, requirement, |text| {
            words
                .iter()
                .find(|(word, _)| *word == text)
                .map(|(_, choice)| *choice)
        })
    }

    pub(crate) fn text(
        &mut self,
        name: &'static str,
        default: &'static str,
    ) -> Result<String, InvalidVariable> {
        self.parsed("text", name, default, "not be empty", not_empty)
    }

    /// `kind` is `text`, `path` or `url`.
    pub(crate) fn optional_text<T: From<String>>(
        &mut self,
        kind: &'static str,
        name: &'static str,
    ) -> Result<Option<T>, InvalidVariable> {
        self.optional(kind, name, "not be empty", |text| {
            not_empty(text).map(T::from)
        })
    }

    pub(crate) fn optional_secret(
        &mut self,
        name: &'static str,
        minimum_length: usize,
    ) -> Result<Option<SecretString>, InvalidVariable> {
        let requirement = format!("have at least {minimum_length} characters");
        self.optional("text", name, requirement, |text| {
            (text.chars().count() >= minimum_length).then(|| text.into())
        })
    }
}

fn not_empty(text: &str) -> Option<String> {
    (!text.is_empty()).then(|| text.to_owned())
}
