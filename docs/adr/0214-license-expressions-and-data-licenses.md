# ADR-0214: How the license expression with an exception, a data license and the psycopg pool are settled

- **Status:** Proposed
- **Date:** 2026-12-21
- **Topic:** Tooling, CI/CD and license
- **Related:** completes ADR-0094 (accepted licenses, corrections) and ADR-0078 (dated exceptions); follows ADR-0097

## Context

Sixteen dependency exceptions of `osv-scanner.toml` end on 2027-03-12, the first day they no longer hold. ADR-0097, accepted, settles two of them, `psycopg` and `psycopg-binary`. The other fourteen are of three kinds:

- `psycopg-pool`, the connection pool of the same family under the same LGPL-3.0-only, which Procrastinate (ADR-0053) requires. ADR-0097 does not name it and says that no other package is covered.
- Twelve npm packages of the Bytecode Alliance (`@bytecodealliance/jco-node-fs` and its platform builds, `jco-transpile`, `preview2-shim`, `preview3-shim`), which the translation compiler's SDK asks for. Their license is the expression `Apache-2.0 WITH LLVM-exception`: the Apache License 2.0, which ADR-0094 accepts, with an exception that removes obligations for compiled output and adds none.
- `caniuse-lite`, the browser-support data that Babel's browser list reads at build time. Its license, CC-BY-4.0, is a license for data that asks for attribution. None of the data reaches the built frontend. ADR-0094 accepts software licenses only.

The scanner's `--licenses` option takes plain SPDX identifiers: it refuses the expression `Apache-2.0 WITH LLVM-exception` as an item of the list (tried with the pinned version), so the expression cannot be added to the accepted licenses of `mise.toml`.

## Decision

- **`psycopg-pool`** is accepted under the LGPL on the same terms as ADR-0097: unmodified, installed from the lockfile, with its license text in the image. Its entry loses its date and `exception_dates.py` lists it with this record, once this record is accepted; until then it keeps its date.
- **The twelve Bytecode Alliance packages** get a correction each, `license.override = ["Apache-2.0"]`, with a reason and no date, in place of their dated exceptions. This stretches ADR-0094's correction, meant for data that is missing or wrong: the scanner's data is right, but it states an expression the list cannot hold, and the license that matters for the list is Apache-2.0, which stays accepted. The record chooses this on purpose, as the least bad way to keep the tools without a yearly renewal. The check of the exception files already treats a correction as needing a reason only. The reason of each says what the exception is, so it can be read again when the package is updated. Tried: with the twelve corrections and no exception, the scan of `pnpm-lock.yaml` passes.
- **`caniuse-lite`** keeps a dated exception, renewed once to 2027-12-21, with its reason. CC-BY-4.0 is not added to the list: it is a data license, and the list is for software. If, at that date, the package is still used, the next record decides whether data licenses are accepted for build-time tools.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **Corrections for the twelve; a renewed dated exception for the data (chosen)** | Nothing to renew for the tools whose license is accepted; the data license stays judged | A correction states Apache-2.0 and leaves the exception out of the scan's data |
| Add the expression to `--licenses` | The most direct | The scanner refuses it |
| Add `LLVM-exception` as a separate accepted identifier | Possible in the list | It is an exception, not a license; the list would accept it for any package |
| Renew the twelve dated exceptions | No decision | The habit of renewing without reading (ADR-0094) |
| Accept CC-BY-4.0 for data | No exception for `caniuse-lite` | Opens the list to every data license at once; attribution is owed if the data is ever distributed |
| Drop the translation compiler or the browser list | No exception | A major change for a license formality |

## Consequences

- If this record is accepted, `osv-scanner.toml` changes in the same pull request: the `psycopg-pool` entry loses its date, twelve entries become corrections, the `caniuse-lite` date moves to 2027-12-21. Until then the fourteen entries end on 2027-03-12, and the check of the exception files fails from that day.
- A later version of one of these packages under another license is not noticed while the scanner's data stays as it is; the reasons say what was read.

**Depends on:** ADR-0078, ADR-0094, ADR-0097.
