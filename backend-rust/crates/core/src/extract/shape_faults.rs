//! What serde refuses, in the codes of the contract. serde says the kind of a fault in its message
//! only, so the table reads how a message starts; what follows may quote the value and is dropped.

use serde_path_to_error::{Path, Segment as SerdeSegment};

use crate::problems::{FieldCode, FieldError, Segment};

const MISSING_FIELD: &str = "missing field `";
const UNKNOWN_FIELD: &str = "unknown field `";

/// How the message of each kind of fault starts. The tests of `extract` show each one, so an
/// update of a library that words it otherwise fails there. The rest is `invalid`.
const CODES: &[(&str, FieldCode)] = &[
    (MISSING_FIELD, FieldCode::Required),
    (UNKNOWN_FIELD, FieldCode::UnknownField),
    ("unknown variant `", FieldCode::InvalidChoice),
    ("invalid type: ", FieldCode::InvalidType),
    // A parameter of an address is a text until it is parsed as a number or a boolean.
    ("invalid digit found in string", FieldCode::InvalidType),
    (
        "cannot parse integer from empty string",
        FieldCode::InvalidType,
    ),
    ("invalid float literal", FieldCode::InvalidType),
    (
        "cannot parse float from empty string",
        FieldCode::InvalidType,
    ),
    (
        "provided string was not `true` or `false`",
        FieldCode::InvalidType,
    ),
    ("UUID parsing failed", FieldCode::InvalidFormat),
];

pub(super) fn code_of(message: &str) -> FieldCode {
    CODES
        .iter()
        .find(|(start, _)| message.starts_with(start))
        .map_or(FieldCode::Invalid, |(_, code)| code.clone())
}

/// Whether the names do not match, whatever the values are.
pub(super) fn names_no_declared_field(message: &str) -> bool {
    message.starts_with(MISSING_FIELD) || message.starts_with(UNKNOWN_FIELD)
}

/// The field a fault is about. serde places a missing one at the object that should hold it.
pub(super) fn field_in_error(source: &'static str, path: &Path, message: &str) -> FieldError {
    let missing = message
        .strip_prefix(MISSING_FIELD)
        .and_then(|rest| rest.split('`').next())
        .map(|name| Segment::Name(name.to_owned()));
    let path = path.iter().filter_map(public_step).chain(missing).collect();
    FieldError::new(source, path, code_of(message))
}

fn public_step(step: &SerdeSegment) -> Option<Segment> {
    match step {
        SerdeSegment::Map { key } => Some(Segment::Name(key.clone())),
        SerdeSegment::Enum { variant } => Some(Segment::Name(variant.clone())),
        SerdeSegment::Seq { index } => Some(Segment::Position(*index)),
        SerdeSegment::Unknown => None,
    }
}
