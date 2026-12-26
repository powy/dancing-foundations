# build(contract): compare a backend's API document with the committed contract

- **Task ID:** 2026-12-25-0933Z_none_contract-comparison-gate
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S13 (part: the gate that compares a backend's documents with the committed ones)
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 90 on docs/nest-spec-documents, base build/backend-setting
- **Feature flag:** none

## Context
A second backend must declare the same API as the reference, or the frontends would not work unchanged with it (CTR-R6, CTR-R35, ADR-0120). `mise run contract-compare -- <backend>` compares the document a backend generated with each committed one. Both are first brought to one form, which rewrites the nullable spelling and removes key order, free text and extensions other than `x-operator-*`. Then the API client generated from each must be identical and `oasdiff` must report no difference. Documents that still differ where neither tool looks fail too. No second backend exists yet, so the tests run the real tools on documents that stand in for one, among them the committed document rewritten as another generator would write it.

## Decisions made during the work
- To confirm: no CI job is added until a second backend exists (CTR-D26).
  A job with nothing to compare would pass whatever the code does. The tests run in the `unit` job; each backend adds its `contract-compare (<backend>)` job.
- To confirm: documents that still differ once normalized fail, even when both tools are silent (CTR-D27, with a pointer in ADR-0120).
  The record names two gates only. Alternatives: print a warning, or document the tolerance.
- To confirm: the normalization also sorts the `required` fields and the `parameters` of an operation (CTR-D27).
  Their order says nothing. Every other list keeps its order, enumerations and unions included.
- To confirm: only `type: [..., "null"]` is rewritten, as CTR-R6 says.
  It stays as written when a constraint such as `not` or `allOf` also applies to null, and a list of values that excludes null makes the field not nullable. Another spelling, such as `oneOf` with a null type, fails the comparison.
- To confirm: `oasdiff` is pinned at 1.46.0 (2026-12-16); ADR-0120 cites 1.43.0.

## Findings
- `oasdiff` ignores the order of an enumeration, and takes a response schema written in place for the component it copies. The generated client shows both.
- Neither tool shows `explode` on a response header, nor the order of an enumeration inside one.
- `oasdiff` reads options from a file named by `OASDIFF_CONFIG`, which could hide a difference: the comparison removes its variables.

## Open points
- The CTR-S13 row of the spec gains only this report's link. Its status text still counts the normalization and this comparison among what is not built.
- Operations declared as gaps are not left out yet: that comes with the gap file's reader (CTR-R36).
- From memory, not checked: utoipa writes a nullable reference as `oneOf` with a null type. The Rust backend may need one more rule in the normalization.
- The tools of `mise.toml` are pinned by version, without a checksum. A mise lockfile would cover them all.

## How to check
- `cd scripts && uv run --locked pytest tests/test_openapi_normalization.py tests/test_contract_comparison.py`
- Copy `contract/openapi.json` to `backend-demo/openapi.generated.json`: `mise run contract-compare -- demo` passes. Rename an `operationId` in the copy: it fails and shows the line. Delete `backend-demo/` afterwards.

## Verification
- The first 36 tests were seen failing before the code. 13 of the 14 cases added after the review failed on the version reviewed; the other fails without the `oasdiff` option it covers. All 50 pass.
- Arbiter, at the red-test gate: one change required, an assertion tied to an indentation; made, then approved. It also approved moving the case of a schema written in place, which `oasdiff` does not report, to the test of the whole comparison, and the cases added after the review.
- Review: correctness, design, risk and a general one, then the arbiter. One blocking finding, the differences neither tool shows: fixed. The accepted minor ones are fixed. Rejected: a checksum for `oasdiff` alone, and rewriting the status text of the slice's row (both under open points).
- General review: done
- The fast check passed: lint, types, unit, frontend, database, migrations, schema, secret scan, conformance and the end-to-end smoke test; only this section was edited after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". The whole end-to-end suite was therefore not run.
- Size: about 960 changed lines without this report, above 400 because of the tests (about 630 lines), which hold the stand-in documents and the planted differences.
