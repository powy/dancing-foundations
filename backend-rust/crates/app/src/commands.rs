//! The command line (RUST-D32).

use std::ffi::OsString;

use clap::{Parser, Subcommand};

#[derive(Debug, Parser)]
#[command(name = "app", about = "The Rust backend")]
pub(crate) struct Arguments {
    #[command(subcommand)]
    pub(crate) command: Command,
}

#[derive(Debug, PartialEq, Eq, Subcommand)]
pub(crate) enum Command {
    /// Answer HTTP requests until the process is stopped
    Serve,
}

/// Replaces the arguments that name a command in `contract/commands.md` by the command's name:
/// `-m app.serve`, which every image takes, is `serve`.
pub(crate) fn with_command_names(arguments: Vec<OsString>) -> Vec<OsString> {
    match arguments.as_slice() {
        [program, option, module, rest @ ..] if option == "-m" && module == "app.serve" => {
            [program.clone(), "serve".into()]
                .into_iter()
                .chain(rest.iter().cloned())
                .collect()
        }
        _ => arguments,
    }
}

#[cfg(test)]
mod tests {
    use clap::Parser;

    use super::{Arguments, Command, with_command_names};

    fn command_of(arguments: &[&str]) -> Option<Command> {
        let arguments = arguments.iter().map(Into::into).collect();
        Arguments::try_parse_from(with_command_names(arguments))
            .ok()
            .map(|parsed| parsed.command)
    }

    #[test]
    fn a_command_has_its_name_and_the_arguments_of_the_contract() {
        assert_eq!(command_of(&["app", "serve"]), Some(Command::Serve));
        assert_eq!(
            command_of(&["python", "-m", "app.serve"]),
            Some(Command::Serve)
        );
    }

    #[test]
    fn anything_else_is_refused() {
        for arguments in [
            &["app"][..],
            &["app", "unknown"],
            &["app", "-m"],
            &["app", "-m", "app.unknown"],
            &["app", "serve", "-m", "app.serve"],
            &["app", "serve", "--port=1"],
        ] {
            assert_eq!(command_of(arguments), None, "{arguments:?}");
        }
    }
}
