//! The lowest level of the backend (ADR-0178): it depends on no other crate of the workspace,
//! and every other crate, except `auth`, may use it.

pub mod clock;
pub mod flags;
pub mod ids;
pub mod settings;
pub mod variables;
