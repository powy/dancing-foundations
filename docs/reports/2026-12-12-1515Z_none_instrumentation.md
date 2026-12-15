# feat(backend): add OpenTelemetry, JSON logs with redaction and an observability profile

Stack: 8 of 17 on build/services-and-roles, base feat/ordered-shutdown

- **Task ID:** 2026-12-12-1515Z_none_instrumentation
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 8 of 17 on build/services-and-roles, base feat/ordered-shutdown
- **Feature flag:** none

## Context
The backend now follows ADR-0050. Traces and metrics come from the OpenTelemetry SDK, which starts once per process from the lifespan and never at import; the FastAPI and SQLAlchemy instrumentations feed it. No exporter exists unless an OTLP endpoint is configured through the standard `OTEL_*` variables. Logs are JSON lines through the standard logging module, each with `request_id`, and with `trace_id` and `span_id` when a span is open. A redaction filter removes the values of secret keys, passwords in URLs and secret pairs in messages, and an exception is logged as its type and frames, never its message. A received `X-Request-ID` is kept only when it is 8 to 64 letters, digits, `-` or `_`; otherwise the server makes a UUIDv7 and returns it in the header. Spans hold the route template and no address, query, caller address, user agent, exception text or bound SQL value, and the server's own access log, which writes the query string, is replaced by one line holding the route template. A compose profile and the task `mise run services:observability` start Grafana's all-in-one image for a local view of traces, logs and metrics; nothing else needs it.

## Decisions made during the work
- To confirm: the JSON formatter and the redaction filter are written in the repository (about 100 lines) on top of the standard `logging`, with no JSON-logging dependency, as ADR-0050 chooses the standard module with a formatter. Alternative: `python-json-logger`.
- To confirm: the SDK providers are global and installed once, by `start_telemetry` called from the lifespan; `create_app` only marks the application for instrumentation, which uses the API's no-op providers until then. A module-level variable holds the first start because OpenTelemetry cannot replace its providers. Tests add an in-memory exporter to that provider.
- To confirm: the instrumentation of `httpx` is not added, since no adapter exists and `httpx` is not an application dependency (ADR-0065); the first adapter's slice adds it. ADR-0050 lists `httpx` among the default instrumentations.
- To confirm: spans are cleaned by a first span processor (`MessageScrubber`) that replaces the status description and the exception events of an ended span in place, through two private fields of the SDK span, since the SDK has no public way to change a span once it has ended. The instrumentations record the exception message (and PostgreSQL's error detail, which repeats the submitted value) otherwise. A test with a raised exception and a failing query shows the marker absent. An SDK upgrade that renames the fields fails these tests.
- To confirm: the server span's address, client address and user agent are blanked, not removed, since a span attribute cannot be deleted; the route template stays in `http.route` and in the span name. Client addresses are treated as personal data (ADR-0050 does not say).
- To confirm: uvicorn's access log is off and a line written by the application replaces it (`app.access`: method, route template or `unmatched`, status, duration); `uvicorn` logs are configured by the application (`log_config=None`). `httpx` and `httpcore` loggers are held at WARNING because `httpx` logs each call's full address, and a signed storage URL is a secret.
- To confirm: `otel_service_name` defaults to `app`, so a derived project sets `OTEL_SERVICE_NAME`. The SDK would otherwise name the service `unknown_service`.
- To confirm: the observability image is `grafana/otel-lgtm:0.11.0`, the version the proof below ran against; it is not the newest tag, and Renovate proposes updates. Ports are `GRAFANA_PORT` (3000) and `OTLP_HTTP_PORT` (4318), on the loopback only, in `.env.example`.
- To confirm: Renovate groups the `opentelemetry-*` packages (ADR-0050, "Versions"), with a test in `scripts/tests/test_renovate.py`. Pins are exact: SDK and exporter 1.46.1, instrumentations 0.67b1. The exporter brings `requests` and `protobuf` into the lockfile as transitive dependencies; no application code imports `requests`, which Ruff bans.
- To confirm: the telemetry flush at shutdown runs in a thread and waits at most 2 seconds per signal, after the pool closes; it sits outside the budget `Settings` checks (drain plus timeout against the grace period), which the 4 seconds at most fit within the default values.
- No decision record was written: each choice stays within ADR-0050, except the deviations above (`httpx`, the scrubber), which are listed for confirmation.

## Findings
- The OpenTelemetry SQLAlchemy instrumentor is a singleton that ignores every engine after the first; a process that starts an application twice (the tests) left the second untraced. `instrument_engine` removes the previous instrumentation first.
- The FastAPI instrumentation records the exception message, and the SQLAlchemy one records `str(exception)` as the span status. PostgreSQL's text for a uniqueness violation contains `Key (email)=(…)`. Without the scrubber, every 409 would export the submitted value.
- `httpx`'s own logger writes each request's full URL at INFO.

## Open points
- A response of Starlette's server-error middleware (an unhandled exception) is built outside the request middleware, so that 500 carries no `X-Request-ID`, and uvicorn's log line of the exception is written after the identifier and span are closed. The access line still has the identifier. The error handlers of ADR-0083 should set the header and log the exception inside the request.
- Not built yet, for lack of what they measure: the database pool usage metric, the transaction span of the unit of work (ADR-0009), the end-to-end test that sends a marker through a password reset, an invitation and an upload, and the N+1 query test. `OTEL_EXPORTER_OTLP_PROTOCOL` is ignored: the exporters are HTTP and protobuf.
- `mise run dev:api` (`fastapi dev`) still prints uvicorn's access log with the query string; it is a development convenience, and the production entry point has it off.
- Redaction by key name and by `name=value` patterns is one layer; ADR-0050's other layers (tokens in the URL fragment, route templates) are not enforced by this code.

## How to check
From a fresh checkout of the branch, with the tools installed (`mise install`):
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, then `mise run test`.
- By hand, in a second terminal: `mise run services:observability`, then `mise run migrate`, then run the API with `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 OTEL_SERVICE_NAME=api APP_PORT=8123 APP_ENVIRONMENT=development mise run serve:api`, send `curl -i -H 'X-Request-ID: manual-request-01' 'localhost:8123/readyz?token=x'`, and read the trace in Grafana (`localhost:3000`, Tempo, service `api`). The log line of the request has the same `trace_id`.
- The faults: remove `handler.addFilter(RedactionFilter())` in `app/core/logs.py` and `tests/test_logs.py` fails on two tests; remove `_VALID.fullmatch(received)` in `app/core/request_id.py` and eight tests of `tests/test_request_context.py` fail.

## Verification
- `mise run lint`: passes (Ruff, Import Linter 5 contracts kept, zizmor). `mise run typecheck`: no issues in 34 and 51 files.
- `mise run test:unit`: 473 passed in `scripts/`, 148 passed in the backend. `mise run test`: 191 passed, which include the shutdown tests on a real process and the database test of SQL spans.
- `mise run scan:dependencies`: no vulnerability; licenses accepted.
- Observability profile, by hand: with the stack up and the API started with an endpoint, one request to `/readyz?token=…` produced a trace in Tempo through Grafana with the spans `GET /readyz`, `connect` and `SELECT`; the query value was found nowhere in the trace. The log line of the request carried the same `trace_id` and the received `request_id`. The image runs on the local machine only; this is not part of any automatic check.
- Faults seen failing: the redaction filter removed (2 tests fail), the request identifier format check removed (8 tests fail); both restored.
- Red-test gate: the tests were written together with the code, and the arbiter agent was not asked for a verdict.
- Review: one round with a correctness, a design and a risk reviewer, on the diff against the base branch. Accepted and fixed, each with a test: exception and database error text in spans, the instrumentor ignoring a second engine, the blocking flush at shutdown, a log call with wrong arguments raising, gaps in message redaction (names, JSON pairs, `Basic`, non-plain values, quadratic backtracking), the caller address and user agent on spans, the header constant, the Renovate group. Kept as open points: the 500 response without the header, the pool metric and transaction span, the development access log. Minor design findings left as they are: the `Telemetry` pair and its module-level start state. No blocking finding is open; the fixes were not given a second review round, only the checks above.
