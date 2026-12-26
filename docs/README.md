# Documentation

One line per document. How to work in the repository (commands, structure, rules) is in [AGENTS.md](../AGENTS.md) and [CONTRIBUTING.md](../CONTRIBUTING.md), at the root.

| Document | What it holds |
| --- | --- |
| [adr/](adr/README.md) | Architecture Decision Records: every technology and architecture choice, one file per decision, with an index by topic |
| [architecture.md](architecture.md) | The levels of the code, who may use what, and the tools that check it |
| [backends.md](backends.md) | What each backend does not do yet compared with the reference, how to declare it, and what may differ for good; its table is generated |
| [connection-budget.md](connection-budget.md) | How many database connections each process holds, the formula for the whole deployment, and the separate migration step |
| [conventions.md](conventions.md) | Coding conventions; read before writing code |
| [default-content.md](default-content.md) | What the project ships by default: pages, flows, example code, legal pages |
| [glossary.md](glossary.md) | One name per concept, used in code, database, API, interface and documents |
| [operations.md](operations.md) | The operations command line: where it runs, what each command guarantees, its exit codes, and what to run in common situations |
| [limits.md](limits.md) | Every limit a person, a client or an operator can meet: its default, what sets it, and what happens when it is reached |
| [implementation-checklist.md](implementation-checklist.md) | Points that are decided and easy to get wrong in code; read the part that matches the work in hand |
| [reports/](reports/README.md) | Optional pull-request reports, and their template |
| [screenshots/](screenshots) | The pictures of the README, written by `mise run screenshots`, never by hand |
| [specs/](specs/_template.md) | Optional feature specs, and their template |
| [starting-a-project.md](starting-a-project.md) | The steps to start a new project from this foundation; deleted in that project, with this line |
