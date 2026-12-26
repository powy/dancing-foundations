//! Generates the public codes from `contract/problem-codes.json` (ADR-0179, CTR-R8): one variant
//! per code, whose fields are the parameters the code allows. A response is built from a variant,
//! so it cannot hold a code or a parameter the contract does not list.

use std::error::Error;
use std::fmt::Write;
use std::path::Path;
use std::{env, fs};

use serde_json::{Map, Value};

const REGISTRY: &str = concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../../../contract/problem-codes.json"
);

fn main() -> Result<(), Box<dyn Error>> {
    println!("cargo::rerun-if-changed={REGISTRY}");
    println!("cargo::rerun-if-changed=build.rs");
    let registry: Value = serde_json::from_str(&fs::read_to_string(REGISTRY)?)?;
    let mut code = generated_enum(
        "Code",
        "What a refused or failed request is answered with.",
        entries(&registry, "codes")?,
    )?;
    code.push_str(&generated_descriptions(entries(&registry, "codes")?)?);
    code.push_str(&generated_enum(
        "FieldCode",
        "What is wrong with one field of a request.",
        entries(&registry, "field_codes")?,
    )?);
    let folder = env::var("OUT_DIR")?;
    fs::write(Path::new(&folder).join("problem_codes.rs"), code)?;
    Ok(())
}

fn entries<'r>(registry: &'r Value, list: &str) -> Result<&'r Map<String, Value>, Box<dyn Error>> {
    Ok(registry[list]
        .as_object()
        .ok_or_else(|| format!("{list} is not an object"))?)
}

/// The enum, with what each variant says of itself: its name in the contract and its parameters.
/// `samples` gives the tests one value of each variant.
fn generated_enum(
    enum_name: &str,
    description: &str,
    entries: &Map<String, Value>,
) -> Result<String, Box<dyn Error>> {
    let (mut variants, mut names, mut params, mut samples) =
        (String::new(), String::new(), String::new(), String::new());
    for (code, entry) in entries {
        let variant = variant_name(code);
        let fields = parameters(code, entry)?;
        let list = |write: &dyn Fn(&(&str, &str)) -> String| {
            if fields.is_empty() {
                return String::new();
            }
            let written: Vec<_> = fields.iter().map(write).collect();
            format!(" {{ {} }}", written.join(", "))
        };
        let declared = list(&|(name, kind)| format!("{name}: {kind}"));
        let bound = list(&|(name, _)| (*name).to_owned());
        let example = list(&|(name, _)| format!("{name}: 1_u8.into()"));
        let pairs: Vec<_> = fields
            .iter()
            .map(|(name, _)| format!("\"{name}\": {name}"))
            .collect();
        let pairs = pairs.join(", ");
        let ignored = if fields.is_empty() { "" } else { " { .. }" };
        writeln!(variants, "    {variant}{declared},")?;
        writeln!(names, "            Self::{variant}{ignored} => \"{code}\",")?;
        writeln!(
            params,
            "            Self::{variant}{bound} => serde_json::json!({{ {pairs} }}),"
        )?;
        writeln!(samples, "            Self::{variant}{example},")?;
    }
    Ok(format!(
        "/// {description}\n\
         #[derive(Clone, Debug, PartialEq, Eq)]\npub enum {enum_name} {{\n{variants}}}\n\n\
         impl {enum_name} {{\n    \
             #[must_use]\n    pub fn name(&self) -> &'static str {{\n        match self {{\n{names}        }}\n    }}\n\n    \
             #[allow(clippy::match_same_arms, reason = \"one arm per code\")]\n    fn params(&self) -> serde_json::Value {{\n        match self {{\n{params}        }}\n    }}\n\n    \
             #[cfg(test)]\n    fn samples() -> Vec<Self> {{\n        vec![\n{samples}        ]\n    }}\n\
         }}\n\n"
    ))
}

/// The status, the title and the type of each code of a response.
fn generated_descriptions(entries: &Map<String, Value>) -> Result<String, Box<dyn Error>> {
    let mut arms = String::new();
    for (code, entry) in entries {
        let status = entry["status"]
            .as_u64()
            .filter(|status| (400..600).contains(status))
            .ok_or_else(|| format!("{code} has no error status"))?;
        let title = entry["title"]
            .as_str()
            .ok_or_else(|| format!("{code} has no title"))?;
        let problem_type = entry["type"]
            .as_str()
            .ok_or_else(|| format!("{code} has no type"))?;
        let ignored = if parameters(code, entry)?.is_empty() {
            ""
        } else {
            " { .. }"
        };
        writeln!(
            arms,
            "            Self::{}{ignored} => ({status}, {title:?}, {problem_type:?}),",
            variant_name(code)
        )?;
    }
    Ok(format!(
        "impl Code {{\n    /// The status, the title and the type.\n    \
         fn description(&self) -> (u16, &'static str, &'static str) {{\n        \
         match self {{\n{arms}        }}\n    }}\n}}\n\n"
    ))
}

/// The parameters of a code with their Rust types. Only numbers exist: a text could hold what was
/// submitted, so a code that needs one is a decision to take here (ADR-0083).
fn parameters<'e>(
    code: &str,
    entry: &'e Value,
) -> Result<Vec<(&'e str, &'static str)>, Box<dyn Error>> {
    entries(&entry["params"], "properties")?
        .iter()
        .map(|(name, schema)| match schema["type"].as_str() {
            Some("integer") => Ok((name.as_str(), "u64")),
            Some("number") => Ok((name.as_str(), "serde_json::Number")),
            _ => Err(format!("{code}: the parameter {name} is not a number").into()),
        })
        .collect()
}

/// `not_found` is `NotFound`.
fn variant_name(code: &str) -> String {
    code.split('_')
        .map(|word| {
            let (first, rest) = word.split_at(word.len().min(1));
            first.to_uppercase() + rest
        })
        .collect()
}
