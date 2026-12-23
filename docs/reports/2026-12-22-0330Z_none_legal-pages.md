# feat: add the legal pages, the cookie policy and a disabled consent banner

- **Task ID:** 2026-12-22-0330Z_none_legal-pages
- **Spec / slice:** none (docs/default-content.md, C05, C06, C07, C09)
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 1 on feat/legal-pages, base main
- **Feature flag:** none

## Context
The four template pages under `/legal/` (legal notice, privacy policy, cookie policy, terms of use) are public, translated into English and a French draft, and linked from a footer on every page. They read the publisher's details from one object, `frontend/src/features/legal/publisher.ts`, whose values are explicit `TO FILL:` placeholders. The cookie policy lists the cookies the site sets, all strictly necessary. A consent banner is mounted at the root but switched off by a constant: it shows nothing and stores nothing until a project adds an optional cookie. When switched on, refusing is as easy as accepting and the choice is kept for six months.

## Decisions made during the work
- To confirm: the publisher's details live in a frontend source file, not in backend configuration.
  Why: a backend configuration would need an API route, a contract change and conformance cases, which is a public-contract choice. Alternative: backend settings plus a public endpoint. If wrong: move the object behind an endpoint and have the production start-up check read it.
- To confirm: the refusal to start in production with a placeholder left (C09) is not built. The helper `placeholders()` is there for it.
- To confirm: the privacy policy and terms describe behavior that is not built yet (warning of inactive accounts, the data export, the re-acceptance of changed terms), as C06, C08 and C09 specify. Revisit the wording if those stay unbuilt at launch.
- To confirm: the consent choice is stored in `localStorage` (not a cookie) for 6 months; the banner has no "change my choice" control yet.
- To confirm: the cookie policy hard-codes the cookie names `__Host-session`, `__Host-oidc` and `PARAGLIDE_LOCALE`; development uses other names for the first two.
- To confirm: the legal notice shows the company fields only; an individual professional deletes lines. The sign-up checkbox does not yet link to `/legal/terms`.

## Open points
The items above marked as not built, plus the terms page showing no version or date.

## How to check
`mise run lint`, `mise run typecheck`, `mise run test:web`; `mise run e2e` for the smoke test; `mise run dev:web` and open `/legal/notice`.

## Verification
- `mise run test:web`: 18 new tests in `features/legal/legal.test.tsx` (19 after the branch review added the blocked-storage case of the banner), all passing; lint and typecheck pass.
- Red-test gate: the arbiter asked for an end-to-end cookie and storage check and for the footer to be proved from a non-legal page; both were added. Its other notes (link order, copy coupling) were left.
- Review: the correctness reviewer found an incomplete cookie list and a wrong language-cookie lifetime (fixed), a future-dated stored choice and blocked storage (fixed); the other points are listed above. The design reviewer's nits were applied except the footer link list and the privacy-policy wording (listed above).
