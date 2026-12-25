//! Release flags: the one list of them, and how they are read (ADR-0089, RUST-R26).
//!
//! A flag hides unfinished work and nothing else. To add one, write a constant for it in this
//! file (`pub const NEW_CHECKOUT: FlagDefinition = FlagDefinition { name: "new_checkout", … };`),
//! list it in `FLAGS`, and mark every line that exists only for it, its definition included, with
//! the comment `FLAG-CLEANUP(<name>): <what to remove and when>`. `repo_checks.flag_cleanup` reads
//! this file: it refuses a flag without a comment, a comment without a flag, and a constant that
//! `FLAGS` does not list.
//!
//! A flag is checked at the edge only: what is below receives the decision as an argument.

use std::collections::BTreeSet;

use crate::variables::{BOOLEAN_REQUIREMENT, InvalidVariable, Variables, parse_boolean, text_of};

/// What a flag is.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct FlagDefinition {
    /// In `snake_case`: `FLAG_<NAME>` overrides the default for an environment.
    pub name: &'static str,
    pub description: &'static str,
    /// The feature's spec, or its ticket.
    pub reference: &'static str,
    pub on_by_default: bool,
    /// Whether the frontend reads it, through `GET /api/config`.
    pub for_frontend: bool,
}

/// Every flag, by its constant: one that is not here is never on.
pub const FLAGS: &[FlagDefinition] = &[];

/// The flags that are on, decided once at start.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct EnabledFlags(BTreeSet<&'static str>);

impl EnabledFlags {
    #[must_use]
    pub fn is_enabled(&self, flag: &FlagDefinition) -> bool {
        self.0.contains(flag.name)
    }
}

/// The value of a flag that no variable sets.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum UnsetFlags {
    TakeTheirDefault,
    /// In the test environment, so the tests run what is being built.
    AreOn,
}

/// The flags that are on, given the environment.
///
/// # Errors
///
/// The first `FLAG_<NAME>` of a declared flag that is not `true`, `false`, `1` or `0`.
pub(crate) fn enabled_flags(
    definitions: &[FlagDefinition],
    variables: &Variables,
    unset_flags: UnsetFlags,
) -> Result<EnabledFlags, InvalidVariable> {
    let mut enabled = BTreeSet::new();
    for flag in definitions {
        let name = format!("FLAG_{}", flag.name.to_ascii_uppercase());
        let is_enabled = match text_of(variables, &name)? {
            Some(text) => parse_boolean(text.trim())
                .ok_or_else(|| InvalidVariable::new(name, BOOLEAN_REQUIREMENT))?,
            None => flag.on_by_default || unset_flags == UnsetFlags::AreOn,
        };
        if is_enabled {
            enabled.insert(flag.name);
        }
    }
    Ok(EnabledFlags(enabled))
}

#[cfg(test)]
mod tests;
