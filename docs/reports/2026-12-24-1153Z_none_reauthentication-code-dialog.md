# feat(auth): offer the emailed code where the pages ask for the password

- **Task ID:** 2026-12-24-1153Z_none_reauthentication-code-dialog
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 3 of 3 on feat/oidc-sign-up-and-linking, base feat/reauthentication-code-api
- **Feature flag:** none

## Context
An account made through an identity provider has no password, so its owner could not change its address, download its data export, delete it, or delete an organization from the pages: each of these forms asked for a password. The API already accepts a code sent by email instead (ADR-0070, point 1); the pages now offer it.

The five forms share one part. It reads the account's sign-in methods and shows the password field or, when there is no password, a button that sends a code to the account's address, then a field for the code. A wrong or expired code, and a limit reached, each have their own sentence, in English and in French.

A code works once, but the proof it gives lasts a few minutes. When the action itself is refused, for example because the organization's name was mistyped, trying again does not ask for another code.

An end-to-end test signs a person up through the mock identity provider, reads the code in the caught email and deletes the account with it, after checking that the API refuses a sensitive request without a new proof. The end-to-end stack gains the mock provider and a second process of the application for it.

## Decisions made during the work
- To confirm: the code is the only thing these forms offer to an account without a password. ADR-0070 names a new sign-in at the provider as the first choice for such an account, but the pages do not know yet that a provider is configured. The button that starts it can be added beside the code later.
- To confirm: every form that asks for a proof of identity changed, the two organization forms included. Changing the profile page alone would have left a person without a password unable to delete their organization.
- To confirm: a wrong password in an organization form now reads "The password is not right.", as on the profile page, instead of "The password is incorrect."
- To confirm: a code that is wrong and a proof that has grown too old show the same sentence, since the person does the same thing about both: ask for a new code.
- To confirm: after each download of the export the form asks for a new proof. The browser fetches the file itself, so a proof grown too old would open a page showing the API's error.
- To confirm: in the end-to-end stack, the process that signs in through the provider runs as `development`, because production refuses a provider over `http`. The application at `https://localhost` keeps its production settings. It is recorded in ADR-0101.

## Findings
- The form shown to the last member who leaves an organization disappeared while it was being sent, and lost what was typed. It now stays; otherwise each mistake would have cost a new code, and an account can ask for five an hour.
- A sign-up counts as a recent proof of identity, so a first version of the end-to-end test would have passed without the code. The process it uses now accepts a proof for five seconds only.

## Open points
- Signing in or out does not clear what the pages have read. Someone who switches accounts in the same tab can see the previous account's sign-in methods for a short time. The forms recover when a code is offered to an account that has a password; in the other direction, the page asks for a password until it reads the methods again.
- Whether the leave form is open is kept as state; it could be computed from the last answers, as the email form does, but it would then stay open after a refusal that closes it today.
- The tests of the sign-in methods page write by hand two objects that now exist as constants in the same file.

## How to check
- Read `frontend/src/components/use-identity-proof.ts` first: it holds the behavior. `identity-proof-field.tsx` beside it is what the person sees.
- `mise run test:web` runs the tests of the forms.
- `mise run e2e` runs the whole journey, in `e2e/tests/reauthentication-code.spec.ts`.

## Verification
- Tests before the code: the arbiter first asked for four changes (the API's real answer to a malformed code, a new code after a proof grown too old, the same case in the organization forms, no mention of a password in the leave form), then approved them. 15 tests failed before the code.
- Review: correctness, design, risk and a general one, then one triage by the arbiter. Nothing blocking, nine minor findings: seven fixed, two left as the last two open points.
- General review: done, findings in .agent-review/round-1/general-review.md
- Size: about 1,200 added lines, a third of them production code. Well over half are tests and the end-to-end stack; the five forms change together because they share the new part.
- Checks on the last commit before this line: ci-check: every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan. The database, conformance and whole end-to-end suites are among those that ran.
