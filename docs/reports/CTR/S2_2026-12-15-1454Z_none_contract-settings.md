# feat(contract): list the settings and the log keys in contract/settings.md, with their tests

- **Task ID:** 2026-12-15-1454Z_none_contract-settings
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S2
- **Ticket:** none
- **PR:** none yet · Stack: 27 of 66 on build/services-and-roles, base build/pnpm-workspace
- **Feature flag:** none

## Context
`contract/settings.md` now lists every environment variable the backend reads, with its type, default and meaning, and the keys every JSON log line carries (`timestamp`, `level`, `message`, `request_id`, `trace_id`, `span_id`). A backend test compares the list with the settings model in both directions (a variable read and not listed fails, and so does one listed and not read), checks each listed default against the model's, and refuses a framework word in a name. A second test writes a real log line and checks it against the required keys (ADR-0123, CTR-R19, CTR-R20).

To make the file true of every line, the formatter now always writes the three identifier keys, with `null` when there is no request or open span; before, it left them out.

## Decisions made during the work
- To confirm: the identifier keys are always present, `null` when absent, rather than documented as "present when set".
  The spec calls them required keys, and a second backend cannot satisfy "sometimes". The alternative was to change no code and word the file loosely. Logged in the agent-log; reverting means the formatter loop in `core/logs.py` and one paragraph of the file.
- To confirm: `FLAG_<NAME>` and the OpenTelemetry SDK's own `OTEL_*` variables are described in prose under the table, not as rows. Flags are declared in code (none yet), and the SDK's variables are defined by OpenTelemetry; the table holds only what the settings model reads.
- To confirm: `APP_ENABLED_FLAGS` is not listed, since `load_settings` computes it and ignores the environment for it.
- To confirm: no backend-specific prefix is chosen; the file says a setting only one backend reads starts with that backend's name, and that none exists. ADR-0123 does not fix the spelling.
- To confirm: the test lives in `backend/tests/` and reads the file by its path from the repository root; it is the FastAPI backend's own comparison, as ADR-0123 asks of each backend.

## How to check
From a fresh checkout of the branch: `mise run test:unit`, which runs `backend/tests/test_settings_contract.py` and `backend/tests/test_logs.py`; then `mise run lint` and `mise run typecheck`. To see the two-way test fail, add a field to `Settings` or delete a row of `contract/settings.md`.

## Verification
`mise run lint` and `mise run typecheck` pass. `mise run test:unit`: 321 passed, 85 deselected (database tests). No red-test gate or review round was run separately: the tests were written with the file, and the change is a document, a test and a four-line formatter change.
