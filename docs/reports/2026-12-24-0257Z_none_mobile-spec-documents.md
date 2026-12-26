# docs(specs): propose the mobile application

- **Task ID:** 2026-12-24-0257Z_none_mobile-spec-documents
- **Spec / slice:** docs/specs/MOB-mobile-app.md, the spec itself (no slice)
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 36 on docs/mobile-spec-documents, base main
- **Feature flag:** none

## Context
The foundation is meant to offer an Android and an iOS application beside its web application. This change adds the spec of that application, a draft, and its 17 decision records, all Proposed: ADR-0105 to ADR-0112 and ADR-0130 to ADR-0138. The index of the decision records lists them in a section of their own and no longer holds their numbers for records kept elsewhere. Nothing is built, and no existing record or spec is edited: each proposed record says which accepted record it would change once accepted.

## Decisions made during the work
- To confirm: the texts are copied as they were drafted, with their sections "Changes from the previous draft" and "Consolidation notes".
  These cite rulings (R1 to R51) of a file, `RECONCILIATION.md`, that is not in the repository. Alternative: remove them, as was done for the backoffice records; no decision would change. Recorded in the agent-log.
- To confirm: seven lines differ from the drafts, to cite no project stage and no document kept outside the repository.
  In the spec (MOB-Q4, MOB-D36, the slicing rationale, the closing notes), the start of the work reads "once the example feature (`items`) exists", as in the backoffice spec, and the early part "during the base's first steps". One line each changes in ADR-0109, ADR-0111 and ADR-0131. Recorded in the agent-log.
- To confirm: the existing documents that call the mobile records "proposed separately" or "not in the repository yet" are not edited; one sentence of the index says they were written earlier.
  They include the specs CTR and BKO. Alternative: correct each of them in a documents change. Recorded in the agent-log.
- To confirm: the open questions of the spec (MOB-Q1 to MOB-Q21) keep the default answers written in its table; none is answered here.

## Findings
The review compared the drafts with the repository. The texts were left as drafted; these statements are wrong or out of date today:
- MOB-S1 is `todo`, but the workspace, its single lockfile, the catalog and `packages/api-client` exist. Still missing: `react` in the catalog, and a rule in `frontend/.dependency-cruiser.cjs` against importing another application.
- Contract point 1 calls the active sign-in providers of `GET /api/config` existing; the route gives only the flags and the enabled languages.
- Contract point 7 calls the update of the display name existing; `contract/openapi.json` has no route for it.
- Contract point 12 and ADR-0107 propose a `GET` to start a provider sign-in; the built start is `POST /api/auth/oidc/sign-in`, with the CSRF proof. A `GET` that stores a record would be a second exception to ADR-0018, not declared.
- Contract point 5 contradicts `CONF-SESSION-001`, which refuses a request without an `Origin`: MOB-S4 has to change that case.

## Open points
To settle before MOB-S9, first: **ADR-0107 allows a private link scheme as the return address on iOS before 17.4**, saying another application cannot take the redirect. Another application could start the flow itself with the same scheme and receive a session token, the attack the same paragraph describes for Android (the iOS behavior was not checked in Apple's documentation). It also contradicts ADR-0135, ADR-0136 and MOB-R29. Recommended: verified HTTPS links in every distributed build, and no provider sign-in below iOS 17.4.

Before the slice named:
- MOB-S3: the end-to-end proxy publishes no port and serves only `localhost`, so an emulator cannot reach it; ADR-0108 and MOB-Q19 give two different fallbacks if Paraglide fails its check.
- MOB-S4: the bearer cases are placed in `conformance/auth/` by the spec and in a `mobile/` folder by ADR-0124; ADR-0107 ends the other sessions after an email change, which `CASE-AUTH-014` does not.
- MOB-S6: an account without a password cannot use the web's deletion form; sign-up accepts no `Idempotency-Key`, which MOB-R32 asks for.
- MOB-S7: the spec refuses only bearer requests below the minimum version, ADR-0111 every request but two; the version as a metric dimension has no bound (ADR-0134).
- MOB-S9: the exchange code is in the query of the return address, which proxies may log; ADR-0107 shows a different page for an address that already has an account, which ADR-0070 avoids.
- MOB-S10: on older Android versions a new link path needs a new build, not only a setting (ADR-0135).
- No slice: the push registration uses `PUT`, which ADR-0062 refuses, and an expired session's device would still be notified until the purge (ADR-0132); a desktop shell that loads its files from disk meets CORS (ADR-0137).
- Smaller: ADR-0131 omits `backend/` from the changes that run the mobile jobs, unlike ADR-0109 and ADR-0110; touch targets are 44 points in MOB-R17 and 48 dp on Android in ADR-0106.

The index gives 0215 as the next free number, which is taken. It was so before this change and is left as it is.

## How to check
- `git diff --stat main...HEAD` lists the spec, 17 records, the index and this report, and nothing else.
- `grep -L "Status:\*\* Proposed" docs/adr/010[5-9]-*.md docs/adr/011[0-2]-*.md docs/adr/013[0-8]-*.md` prints nothing.
- `cd scripts && uv run --locked python -m repo_checks.record_numbers ../docs/adr` accepts the numbers.
- The section "Mobile application" of `docs/adr/README.md` has one row per record, each opening its file.

## Verification
The fast check passed: lint, types, unit, frontend and database tests, migrations, schema, secret scan, record numbers, conformance and the end-to-end smoke test; only this paragraph was written after it. Its last line: "every job of the fast check passed; left to GitHub's CI: dependencies,services,compatibility,image,image-scan,e2e (the smoke test ran)". The whole end-to-end suite was therefore not run.
No test was written: the change holds documents only, so the red-test gate did not apply.
Review: four reviews (correctness, design, risk, and a general one), then an arbiter. One finding was raised as blocking, the iOS return address above; the arbiter downgraded it, since the text is a proposal, is not built and belongs to a later slice. Two index rows (ADR-0107, ADR-0135) that did not say what their record says were corrected. The other findings are listed above.
General review: done
Size: 1,573 added lines before this report, all documents.
