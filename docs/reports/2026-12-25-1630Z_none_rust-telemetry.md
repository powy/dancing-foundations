# feat(backend-rust): record requests in traces, metrics and JSON logs

- **Task ID:** 2026-12-25-1630Z_none_rust-telemetry
- **Spec / slice:** docs/specs/RUST-rust-backend.md, slice RUST-S0b (part: traces, metrics and JSON logs)
- **Ticket:** none
- **PR:** none yet · Stack: 5 of 86 on docs/rust-spec-documents, base feat/rust-serve
- **Feature flag:** none

## Context
The Rust backend now writes its logs as JSON lines with the keys of `contract/settings.md` (RUST-R5). Each request it answers leaves a span, a measure of its duration and an access line that share their identifiers (RUST-R25). Without an `OTEL_EXPORTER_OTLP_*` endpoint, no exporter exists and nothing leaves the process.

What deserves the most attention: `crates/core/src/logs.rs`, which decides what a line may hold; `crates/core/src/telemetry.rs` and its `export_client.rs`; and the correction of ADR-0179.

## Decisions made during the work
- To confirm: the logs are written by a small layer of our own, on standard error, and take the `regex` crate (RUST-D61).
  The JSON format of `tracing-subscriber` does not write the contract's keys. Alternative: that format, and another contract.
- To confirm: the exporters send over HTTP with hyper, rustls and `ring`, not `reqwest` (RUST-D62).
  `reqwest` brings certificates under a license that RUST-D57 set aside. An endpoint that holds a password is refused at start. Alternative: accept that license.
- To confirm: a failure is logged by the type of its error and its place, never by its text (RUST-D63).
  This corrects ADR-0179, which sent the causes to the logs. The cause must then be found from the place. Alternative: log the texts, redacted by key names.
- To confirm: only the spans opened with our own target are exported (RUST-D64).
  Alternative: export all of them and remove the known secrets.
- To confirm: the metrics have OpenTelemetry's stable names, which differ from those of the Python backend (RUST-D65).
  A dashboard is not shared between the two. Alternative: the older names.
- To confirm: the texts of a library's log event are never written (RUST-D66).
  The status that a collector answered is then not in the logs. Alternative: a list of the events known to hold a value.
- To confirm: a request whose caller leaves before the answer has a span, but no measure and no access line (RUST-D67).
  The Python backend writes its line with the status 500. Alternative: a guard that records it, once its status is chosen.
- To confirm: a log line is written on the thread that serves the request, as in the Python backend.
  If what reads standard error stops reading, requests wait. Alternative: a queue and a thread that writes, which must drop lines or wait when it is full.
- To confirm: `http-body-util`, already in the lockfile through axum, becomes a direct dependency.
  It names the error of an answer that is too long, which must not be sent again. Alternative: let the exporter send the batch again.
- To confirm: Renovate proposes the OpenTelemetry crates in one group.
- Two tests that read a refusal to start and a panic as plain text now read a JSON line, with the same assertions.

## Findings
- SQLx logs a malformed line of the password file (`PGPASSFILE`, `~/.pgpass`) as it is, at `WARNING`.
- The feature `hyper` of `opentelemetry-http` turns HTTP/2 on in our own server, because Cargo merges the features of a crate. A test now sends the first bytes of HTTP/2 and expects a refusal.
- The SDK uses the `OTEL_EXPORTER_OTLP_*TIMEOUT` variables to stop its retries only. The client must apply them to the request itself.
- With no reader, the SDK writes an error for each instrument. Without an endpoint, the instruments therefore come from a provider that does nothing.

## Open points
- The spans of SQL statements and transactions come with the first unit of work.
- The process ends at once on `SIGTERM`, with the spans and measures not sent yet. Sending them comes with the ordered shutdown.
- SQLx reports a problem with the machine's certificates through the `log` crate, which nothing collects here.
- The target of a crate's events must start with `app`, or its texts are redacted: to keep in mind for `auth` and `platform/*`.
- When the process refuses to start after the exporters exist (a port already taken) and the collector does not answer, the line that says why comes up to 5 seconds late. It belongs with the ordered shutdown.
- In a text, the redaction of a quoted secret stops at its first space: `password="a b"` leaves `b`. The Python backend has the same pattern; no text of ours holds one today. To correct in both at once.
- `redact_field` takes more types than its one caller needs, for its tests only, and the client of the exporters has two layers where one would do.

## How to check
- `mise run setup:rust`, then `mise run lint:rust` and `mise run test:rust` (they need `cc`, Docker and the network).
- `mise run services:dev`, then `mise exec -- cargo run -p app -- serve` in `backend-rust/`, and `curl -i http://localhost:8000/healthz`: one JSON line with `"logger":"app.access"` on standard error.
- To see the traces: `mise run services:observability`, and the same command with `OTEL_EXPORTER_OTLP_ENDPOINT` set to the address of its collector.
- In `crates/core/src/telemetry.rs`, make `span_exporter` build an exporter when there is no address: `mise run test:rust` fails.
- To verify on GitHub: the jobs `lint (rust)` and `test (rust)` run and pass.

## Verification
The fast check passed; only this section was edited after it. Its last line: "ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". It does not run the Rust tasks.
By hand on the final code, all passed: `mise run lint:rust`, `mise run test:rust` (118 tests) and `mise run scan:dependencies`, on a machine where a wrapper around zig stood in for `cc`.
Red tests: 27 of 105 failed before the code existed. The arbiter asked for five changes to the tests, made as written.
Deliberate faults: eight, each failed the test meant for it (an exporter without an endpoint, a fixed sampler, a fixed log level, a panic line without identifiers, no panic on the span, an unknown method in the name of a span, the SDK's limits of durations, no traces sent).
Review: four reviews (correctness, design, risk, and a general one), then an arbiter: 16 findings, one blocking, the texts of SQLx in the logs. It is fixed, with 13 minor ones; ten new or changed tests failed before the corrections. Two are left, wholly or in part, under "Open points" or to confirm: the request whose caller leaves, and `redact_field`. None was rejected. The arbiter approved the changes to four tests.
A second set of the same four reviews then read the whole branch, corrections included: 11 findings, none blocking, none rejected by the arbiter. Six are corrected: the refusal of an endpoint with a password lost the name of the variable to use, a malformed endpoint was repaired and accepted, a batch was sent again after an answer that is too long, two smaller ones in the code, and the missing RUST-D67. The three that change the behavior each had a test that failed first, approved by the arbiter. The other five are under "Open points" or to confirm. No review read these last corrections.
General review: done, findings in .agent-review/round-1/general-review.md
Size: about 2,400 added lines without the lockfile and this report, far above 400; about 1,300 are tests. It could have been cut in two: the JSON logs, then the traces and metrics.
