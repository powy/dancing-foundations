# test: prove that personal data stays out of logs and spans

- **Task ID:** 2026-12-23-0036Z_none_personal-data-markers
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 1 on test/personal-data-markers, base main
- **Feature flag:** none

## Context
ADR-0050 says its proof is a unique marker sent through a password reset, an invitation, an upload and a failing validation, with the captured logs and spans searched for it. This adds that test, on a real database with the application's real start-up: the marker is used in email addresses, a file name, a refused role and a wrong password, and every log line the application writes and every span (attributes, events, status) is searched for it. A control test shows the search finds a marker that was logged or traced, and the marker is read back from the outbox to show it did travel. No application code changes: the existing redaction and the route-template spans already satisfy the proof. Not covered: an unhandled error carrying the marker (the span message scrubber), and the worker that delivers the queued email.

## Decisions made during the work
- To confirm: the proof lives in `backend/tests/database/test_personal_data_markers.py` and uses the in-process test client, so it covers the application's logs and spans, not those of uvicorn's access log or of a proxy.
  - Alternative: a conformance case against the production image; it cannot read the logs and spans of the process under test.
- To confirm: the control query that reads the marker back from the outbox runs after the search, because the test's own SQL span carries the marker as a statement literal.

## How to check
From a fresh checkout: `mise run services:test`, then `mise run test -- backend/tests/database/test_personal_data_markers.py`; the first test shows the search can fail, the second sends the marker.

## Verification
The new tests pass with the whole backend suite (1148 passed); `mise run lint` and `mise run typecheck` pass. No red-test gate: the proof exercises existing behavior and found no leak.
