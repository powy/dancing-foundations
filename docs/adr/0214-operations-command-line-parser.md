# ADR-0214: The operations commands are parsed with `argparse`

- **Status:** Proposed
- **Date:** 2026-12-22
- **Topic:** Operations
- **Related:** amends ADR-0074 (which names Typer for the command line); ADR-0123 (rule 2), ADR-0190

## Context

ADR-0074 says the operations commands are written with Typer. When the command line was built, three commands already existed (`app.seed`, `app.storage_check`, `app.argon2_benchmark`), each parsed with the standard library's `argparse`, and `contract/commands.md` gives every command as `python -m <module>` with its arguments. Typer is in the lockfile only as a dependency of `fastapi-cli`, a development tool; it is not a dependency of the production image.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **`argparse` (chosen)** | One way for every command of the base; no new runtime dependency, so no change to the image, the lockfile, the license and vulnerability scans; the commands stay `python -m <module>` as the contract has them | More lines for sub-commands and help than Typer's annotations |
| Typer, as ADR-0074 says | Type annotations give the parser and the help; sub-commands are cheap | A runtime dependency to add and scan; two ways to write a command, or a rewrite of three working ones |

## Decision

- Every command of the backend that a person or a script runs is parsed with `argparse`. The parser is built in one function, the command's work is a function of plain values, and the exit codes are written in the command's module docstring and in `contract/commands.md` or `docs/operations.md`.
- A project that prefers Typer can adopt it for its own commands, and moves the three of the base with them: the services the commands call do not change.

## Consequences

ADR-0074's choice of Typer is amended; the rest of that record stands (explicit operator context, declared operator, audit, retry semantics, diagnostics). Another backend of the contract writes its commands in its own language and never sees this choice.
