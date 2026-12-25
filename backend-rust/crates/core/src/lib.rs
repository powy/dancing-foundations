//! The lowest level of the backend (ADR-0178): it depends on no other crate of the workspace,
//! and every other crate, except `auth`, may use it.

pub mod clock;
pub mod database;
pub mod extract;
pub mod failure;
pub mod flags;
pub mod ids;
pub mod logs;
pub mod problems;
pub mod redaction;
pub mod request_id;
pub mod request_trace;
pub mod routing;
pub mod settings;
pub mod telemetry;
pub mod variables;
