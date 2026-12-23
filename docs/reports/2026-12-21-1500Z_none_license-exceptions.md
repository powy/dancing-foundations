# chore(deps): accept the psycopg license for good and propose how the other license exceptions end

- **Task ID:** 2026-12-21-1500Z_none_license-exceptions
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 1 on chore/license-exceptions, base main
- **Feature flag:** none

## Context

Sixteen license exceptions of `osv-scanner.toml` end on 2027-03-12. The owner accepted ADR-0097 on 2026-12-14, so its status is now Accepted and the two entries ADR-0097 names, `psycopg` and `psycopg-binary`, keep a reason and lose their date. The check of the exception files refuses an undated ignore, so it now allows one only for the license of the packages it lists with ADR-0097, in the PyPI ecosystem. A test reads the status of each record it names. `psycopg-pool` is not named by ADR-0097, so its exception keeps its date. The fourteen other exceptions are unchanged; a new proposed record, ADR-0214, says how each ends: the pool is accepted like its driver, the twelve WebAssembly tools of the Bytecode Alliance become dateless corrections to Apache-2.0, and `caniuse-lite`, whose license is CC-BY-4.0 data, gets a dated exception renewed once.

## Decisions made during the work

- To confirm: the lasting psycopg entries stay `license.ignore = true` with no date, and `exception_dates.py` carries a fixed list of two packages allowed that way. ADR-0097 said the exceptions "become corrections", but a correction must state a license of the accepted list, and LGPL-3.0-only is not on it (and the record refuses adding it). Alternatives: add LGPL to the list (refused by ADR-0097); keep dating the entries.
- To confirm: `psycopg-pool` is not made lasting, although the roadmap line counted three psycopg exceptions: ADR-0097, as accepted, names two packages and says no other is covered, and an accepted record is not rewritten (ADR-0005). ADR-0214 proposes accepting it; the owner decides.
- To confirm: the twelve Bytecode Alliance exceptions and `caniuse-lite` are left as they are in `osv-scanner.toml`, and ADR-0214 is Proposed, as the roadmap asked. The scanner refuses `Apache-2.0 WITH LLVM-exception` in `--licenses`, so accepting the expression in `mise.toml` is not possible; the record proposes corrections instead (tried on a copy of the configuration: the scan of `pnpm-lock.yaml` passes). It proposes renewing `caniuse-lite` to 2027-12-21.
- ADR-0214 takes number 0214; the index's next free number is now 0215.

## How to check

- `uv run --locked --project scripts pytest scripts/tests/test_exception_dates.py`
- `mise run scan:dependencies`
- `uv run --locked --no-dev --project scripts python -m repo_checks.exception_dates .`
- With the date 2027-03-13 (call `repo_checks.exception_dates.main(["."], date(2027, 3, 13))`), the two lasting psycopg entries are not reported; the fourteen dated exceptions are (`psycopg-pool`, the twelve Bytecode Alliance packages and `caniuse-lite`), and the five `.trivyignore` entries that end 2026-12-31.

## Verification

The exception-date tests pass (about 60 with the new cases), and at 2027-03-13 only the fourteen dated entries and the `.trivyignore` ones are reported. `mise run scan:dependencies` and the full project check pass on the branch. The tests were written with the change, with no separate red-test gate. A correctness review, a design review and an arbiter's triage were run; the findings were stale texts, a positional slice of the key list, and missing tests of the package-name and `true` conditions, all fixed. The arbiter judged the first version, which widened ADR-0097's scope to the pool, blocking; it was reverted and the pool moved to ADR-0214.
