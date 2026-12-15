# feat(contract): move the email catalogs to contract/emails and describe each email

- **Task ID:** 2026-12-15-1610Z_none_contract-emails
- **Spec / slice:** docs/specs/CTR-backend-neutral-contract.md, slice CTR-S6
- **Ticket:** none
- **PR:** none yet · Stack: 31 of 66 on build/services-and-roles, base test/conformance-suite
- **Feature flag:** none

## Context
The gettext catalogs of the emails (`messages.pot`, the `.po` of each language and `languages.json`) now live in `contract/emails/`, where every backend can read them, instead of inside `backend/src/app/platform/email/`. Beside them, one `<email>.md` describes each email: its source texts, the named values of each text, and the exact form of its link. `footer.md` describes the one text that exists, the last line of every email, and `contract/emails/README.md` gives the format. The `.po` check of ADR-0076 now reads the new folder and also compares the descriptions with the template: a text of the template in no description, a described text not in the template, named values that differ from the text's parameters, and a description with no `Link:` line or no message each fail `mise run lint`, naming the file and the text. The layout templates stay in the backend. This covers CTR-R23.

## Decisions made during the work
- To confirm: the description is a small line-based Markdown format (`Link:` line and `- "<text>" | values: a, b` lines) so that a check can read it and a person can too, rather than a JSON or YAML file. The alternative, a data file per email, would be stricter but less readable next to the catalogs. The spec leaves the form open.
- To confirm: the `Link:` line is required but its content is free text, not checked: no email with a link exists yet, so the form of a link cannot be validated against anything. The first email that has one tightens this.
- To confirm: `footer.md` is the one description today, though the footer is not an email of its own: it is the text shared by every email and the only text that exists.
- To confirm: `languages.json` moved with the catalogs, since the check reads it with them.

## Open points
- ADR-0076's text still says the catalogs are next to the server code; CTR-R39 makes that correction in the spec's own text-corrections slice (CTR-S12).
- The conformance suite's per-email check (recipient, language, subject, link) comes with the first email and CTR-S8.

## How to check
From a fresh checkout of the branch: `mise run lint` and `mise run test:unit`. To see the check fail, delete the `footer.md` line from `contract/emails/footer.md` and run `uv run --locked --project scripts python -m repo_checks.po_catalogs check`: it names the text in no description.

## Verification
`mise run lint` and `mise run typecheck` pass. `mise run test:unit`: all tests passed after the one corrected expectation (a reworded source now also leaves a stale description, 6 problems instead of 4); `scripts/tests/test_po_catalogs.py` and `test_contract.py` together: 43 passed, 6 of them new tests for the descriptions (CTR-R23). No arbiter or review round was run separately: the tests were written with the code they check.
