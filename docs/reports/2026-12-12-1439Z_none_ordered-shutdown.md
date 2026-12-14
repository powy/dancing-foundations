# feat(backend): stop in order on SIGTERM from a production entry point

- **Task ID:** 2026-12-12-1439Z_none_ordered-shutdown
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 7 of 17 on build/services-and-roles, base feat/startup-checks
- **Feature flag:** none

## Context
Production now starts the API from its own entry point, the module `app.serve`, which runs uvicorn as one process, and the process stops in the order ADR-0080 decides. On `SIGTERM` the shutdown flag is set, so `/readyz` answers 503 and a stream that watches the flag closes; the process waits the draining delay (5 seconds); uvicorn then stops accepting connections and lets requests in progress finish within the shutdown timeout (15 seconds); the lifespan closes the database pool. A second signal skips the wait. As ADR-0087 decides, a small subclass of uvicorn's `Server` replaces `handle_exit`, the handler uvicorn installs for the stop signals, and is the only code that touches uvicorn's internals. Address, port, trusted proxy addresses, keep-alive and the shutdown times are settings, and the settings refuse a draining delay plus a shutdown timeout that reaches the platform's grace period. The shutdown is tested on a real process: a request in progress completes, and with a stream open `/readyz` fails before connections are refused. The same test with uvicorn's own server fails, and a unit test checks the overridden method against the pinned uvicorn version, so an upgrade that breaks the override fails in CI.

## Decisions made during the work
- To confirm: the override replaces `handle_exit`, the handler, not `capture_signals`, the method that installs it. It is a public method name with a small signature, uvicorn still restores the previous handlers and re-raises the signal after the shutdown, and the unit test fails if either method changes. Alternative: replace `capture_signals` with loop-based handlers, which copies more of uvicorn. Logged.
- To confirm: the process ends with the signal re-raised by uvicorn once the shutdown is done (exit status of a process killed by `SIGTERM`), not with status 0. The tests accept both. Alternative: swallow the captured signals, which touches another private attribute.
- To confirm: the dependency is `uvicorn[standard]==0.56.0`, the extras `fastapi dev` already runs with in development (uvloop, httptools, websockets, watchfiles, dotenv), so both environments run the same implementations. It adds nothing to the lockfile, since the development group already resolves them. Alternative: plain `uvicorn`, a smaller production image, but a server that differs from the one the tests run. ADR-0087 names uvicorn and not its extras.
- To confirm: defaults. The process binds to `127.0.0.1:8000` and trusts proxy headers only from `127.0.0.1,::1`; a container sets `APP_HOST` and its proxy's address. Drain 5 s, shutdown timeout 15 s, keep-alive 5 s, platform grace period 30 s (the number to set equal in the host). They take the cautious reading: nothing is exposed or trusted without a setting.
- To confirm: open streams are told to close through the shutdown flag. No stream exists yet; the test route reads the flag, and a stream that does not read it holds the shutdown until the timeout. The rule is in `backend/AGENTS.md`; a stream helper can come with the first real stream.
- To confirm: the shutdown test lives in `tests/database/` and so runs in `mise run test` with the test database, because the process runs the lifespan, which checks the database. The test application is `tests/shutdown_entry.py`: the real application plus a busy route and a stream, served through the same `serve` function. A third test starts `python -m app.serve` itself and checks `/readyz` and the exit.
- To confirm: `mise run serve:api` runs the entry point from the repository root; it is not part of any check.

## Findings
- ADR-0087 rule 4 says the keep-alive timeout is shorter than the proxy's. The usual guidance (AWS load balancers, nginx, Traefik) is the opposite: the application's idle timeout must be longer than the proxy's, or the proxy can send a request on a connection the application is closing and answer 502. The code follows the record, with a default of 5 seconds.

## Open points
- To confirm: ADR-0087 rule 4 should be corrected to "longer than the proxy's idle timeout", and the default raised (for example to 75 seconds, above the common 60-second proxy timeouts) once the proxy is chosen. Nothing changes in the code but one default.
- To confirm: `APP_PLATFORM_GRACE_PERIOD_SECONDS` defaults to 30, Kubernetes' grace period; Docker's `docker stop` kills after 10 seconds. A deployment that does not set it passes the check and can be killed mid-shutdown. Alternative: make it required in production. A preStop sleep of the platform also counts against it.
- `APP_TRUSTED_PROXY_ADDRESSES` is a plain string passed to uvicorn: a wildcard or a malformed network is not refused. Parsing it into networks, and refusing `*` in production, belongs with the proxy configuration.
- An open stream learns of the shutdown by polling the flag. A stream blocked on a queue needs an event set on the loop when the drain starts; add it with the first real stream.
- The extras of uvicorn (`standard`) are not named by ADR-0087; a line in the record would settle it.
- The access log of the last requests may be lost at exit if the output is buffered, since uvicorn re-raises the signal after the shutdown; the image will set unbuffered output.

## How to check
From a fresh checkout of the branch, with the tools installed (`mise install`):
- `mise run lint`, `mise run typecheck`, `mise run test:unit`, then `mise run test` (it starts the test services).
- `mise run test -- tests/database/test_shutdown.py` runs the three process tests in about 9 seconds.
- By hand: `mise run migrate`, `mise run serve:api` with `APP_DATABASE_URL` set to the application role's URL, then `curl -i localhost:8000/readyz` in a loop while sending `kill -TERM` to the process: 200, then 503 for about 5 seconds, then the connection is refused.
- The fault: in `app/serve.py`, make the first test of `handle_exit` always true (the override then stops at once); `tests/database/test_shutdown.py::test_readiness_fails_before_connections_are_refused_and_requests_finish` fails with a broken stream and a process that does not wait.

## Verification
- `mise run lint`: passes. `mise run typecheck`: no issues in 34 and 41 files.
- `mise run test:unit`: 471 passed in `scripts/`, 91 passed in the backend (6 new, in `tests/test_serve.py`).
- `mise run test`: 131 passed, 3 of them the process tests. They check that the server kept accepting connections for the length of the draining delay, and that the busy request ended after connections were refused.
- The deliberate fault above fails the first process test (incomplete stream, as the server stopped at once); restored, it passes. The test with uvicorn's own server passes by asserting that `/readyz` never answered 503.
- Red-test gate: the tests were written together with the code, and the arbiter agent was not asked for a verdict.
- Review: one round, a correctness and a risk reviewer. Fixed: tests that could pass without the drain delay or without the busy request overlapping the stop; any transport error counted as a refusal; a wrong comment and a misnamed test; settings errors could print the input (now hidden); server header and WebSocket protocol switched off. Kept as open points above: the keep-alive rule of the record, the grace period default, the proxy address parsing, polling streams, the extras. No blocking finding is open.
