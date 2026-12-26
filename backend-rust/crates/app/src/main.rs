//! The program of the Rust backend (ADR-0171): one binary, one command per process.

use std::io::Write;
use std::process::ExitCode;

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
            // Nowhere is left to report that standard error is closed.
            let _ = writeln!(std::io::stderr(), "{failure}");
            ExitCode::FAILURE
        }
    }
}
