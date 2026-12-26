//! The program of the Rust backend (ADR-0171): one binary, one command per process.

use std::process::ExitCode;

use app_core::logs::{critical_line, write_to_stderr};
use clap::Parser;

use commands::{Arguments, Command, with_command_names};

mod assembly;
mod commands;
mod health;
mod panics;
mod serve;

#[tokio::main]
async fn main() -> ExitCode {
    panics::write_panics_without_their_message();
    let arguments = Arguments::parse_from(with_command_names(std::env::args_os().collect()));
    let ended = match arguments.command {
        Command::Serve => serve::serve().await,
    };
    match ended {
        Ok(()) => ExitCode::SUCCESS,
        Err(failure) => {
            // Not an event: the process may end before its logs are started.
            write_to_stderr(&critical_line(&failure.to_string(), None));
            ExitCode::FAILURE
        }
    }
}
