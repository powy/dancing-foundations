# ci: add the nightly security scan, switched off until the first deployment

- **Task ID:** 2026-12-23-2055Z_none_nightly-scan
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 1 on ci/nightly-scan, base main
- **Feature flag:** none

## Context
An advisory published after the last merge shows only when someone opens a pull request. ADR-0078 (point 4) asks for a nightly scan of the dependencies and of the production image on `main`, whose result is one GitHub issue, enabled at the first deployment.

The workflow `nightly-scan.yml` runs the scan commands of the pull requests' checks, and the check of the exceptions' expiry dates. Every run is skipped until the repository variable `NIGHTLY_SCAN` holds `on`. The scanners run in a job with no write access; a second job, which runs no scanner, reads what they printed as text and opens, rewrites or closes the issue. A scan that breaks is in the issue like one that found something. `docs/operations.md` says how to turn it on and what to do with a finding.

## Decisions made during the work
- To confirm: the switch is a repository variable (`NIGHTLY_SCAN` = `on`), read by the job's condition. It is turned on without a commit and is off by default. Alternatives: a schedule left in a comment, or the workflow disabled in GitHub's interface, which no file shows. It also holds for a run started by hand. Agent-log: decision.
- To confirm: when every scan passes, the open issue is closed, and a later finding opens a new one. ADR-0078 says only "opens or updates a single GitHub issue listing current findings". Alternative: leave it open, saying that nothing was found. Agent-log: assumption.
- To confirm: a second job of the repository gets a write permission, `issues: write`, which ADR-0078 needs. ADR-0095 said that CodeQL's job was the only one: that sentence is corrected, with no change of its decision, and the test that lists these jobs now names two. Agent-log: decision.
- To confirm: the expiry dates of the exceptions are checked each night too, which ADR-0078's table does not list. Trivy does not read the dates of `.trivyignore`, so an expired exception would keep hiding its finding and let the issue be closed. Agent-log: decision.
- To confirm: both jobs check out `main` and not the run's own commit, so an old run started again scans the current code. Agent-log: decision.
- To confirm: the arbiter agent ran on Opus, because the usage limit of its own model was reached. Agent-log: decision.

## Findings
- For a secret found in an image, Trivy masks the value but prints the lines around it. The issue is as public as the repository, as the log of the `image` job already is.
- In CI, `mise` and Trivy print terminal colors: they are removed before the text goes in the issue.
- The summary table of the image scan alone is over 40,000 characters, and an issue holds 65,536. The findings come last, so the issue keeps the end of each output.

## Open points
- To verify on GitHub: with the variable absent, a run started by hand is skipped. With it set to `on`, a run scans, and its job `report` succeeds. The first failed scan opens the issue, the next one rewrites the same issue, and a run that passes closes it.
- Rewriting an open issue notifies nobody: a second finding, arriving while the first is open, is seen only by reading the issue. A comment at each change would go further than ADR-0078.
- The five exceptions of `.trivyignore` end on 2026-12-31. From that day the check of the dates fails, here and on every pull request, until the base image is updated or they are renewed.

## How to check
- `mise run lint` (zizmor reads the workflow) and `mise run test:unit` (`scripts/tests/test_nightly_scan.py` holds the workflow and the issue).
- The commands of the scan: `mise run scan:dependencies`, `mise run build:image` then `mise run scan:image`, and `uv run --locked --no-dev --project scripts python -m repo_checks.exception_dates .`. Each one passes.

## Verification
- The steps of the job `scan`, taken from the workflow's file and run locally with `bash`: dependencies, image build, image scan and exceptions each end with 0. On a deliberately vulnerable image, and with no image at all, the image scan fails, and the issue's text built from its output (with a stand-in for `gh`) shows the finding or the error.
- The CI jobs, run locally: lint, types, unit tests, web build and tests (175), migrations, secrets, the backend tests on the database (1346), the schema and the end-to-end smoke test passed. The conformance suite failed once, 209 of 210: `CONF-AUTH-013`, a sign-in rate limit, answered 401 where 429 was expected. The report of the organization context (2026-12-22) describes the same intermittent failure in that file: the suite's 60-second window can cut its attempts in two. This change touches neither the backend nor that suite.
- `test_nightly_scan.py`: 33 tests pass. The arbiter first asked for three more proofs (the output of a failed scan reaches the issue, the image is built after a finding in the dependencies, the issue is the workflow's own), then approved the tests, and approved their changes after the review.
- Review: the correctness, design and risk reviewers found nothing blocking. The arbiter accepted the general review's finding on expired exceptions and downgraded two (an old run started again, the length of the block's fence); the three are fixed, with step time limits and tests of the command's reading and closing.
- General review: done, findings in .agent-review/round-1/general-review.md
- Not taken: moving the `gh` functions out of `repo_settings.py` (its comments now name both uses), and replacing `NEEDS` by one variable per scan (same form as `ci_verdict.py`).
