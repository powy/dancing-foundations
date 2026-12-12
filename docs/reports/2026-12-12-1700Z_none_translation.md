# feat(frontend): add translation with Paraglide, a pseudo-locale and a check of the message catalogs

- **Task ID:** 2026-12-12-1700Z_none_translation
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 12 of 17 on build/services-and-roles, base feat/generated-client
- **Feature flag:** none

## Context
Every visible text of the frontend is now a message (ADR-0076). Paraglide compiles `frontend/messages/en.json` and its French draft `fr.json` into typed functions: a missing key, a missing parameter or a misnamed one fails `tsc`. The health page uses them: a simple message, messages with a parameter, a plural (zero, one and two in English and French; zero is singular in French) and a sentence whose link the translator can move. English is the only language compiled into a production build; `ENABLED_LOCALES` names the others, and the French draft is marked "draft, not reviewed" in `messages/languages.json`. Development and tests also compile French and a pseudo-locale generated from English (`Settings` becomes `[Ŝéţţîñĝš·····]`), which the development server shows until a language is chosen.

The compiled functions are not committed, so one command, `pnpm run messages`, runs before `tsc`, the boundary check and the pre-push hook, and the Vite plugin compiles for the development server, the build and Vitest. Two Biome plugins refuse a visible text written in the code, and `mise run lint` checks the JSON catalogs: a missing, extra or empty message, invalid syntax, a parameter or markup mismatch between languages, and a language without a declaration or a status. ADR-0098 records how the build derives its languages.

## Decisions made during the work
- To confirm: `@inlang/paraglide-js` 3.5.1 and `@inlang/paraglide-js-react` 1.0.5 are added at exact versions. ADR-0076 names Paraglide and its React markup adapter and was written against version 2.21; version 3 is the current major and keeps the typed functions, the Vite plugin and the catalog format. Alternative: version 2.29.3. Recorded in ADR-0098 (Proposed).
- To confirm: Paraglide downloads its catalog-format plugin, at the version pinned in `frontend/project.inlang/settings.json`, from a CDN each time it compiles, and caches it in `frontend/project.inlang/cache/` (not committed). The compiler accepts no local path for a plugin. A clean checkout therefore needs the network for the first compile, and the download has no integrity check beyond the pinned version. Alternative: commit a copy of the plugin and give its content as a `data:` address. Recorded in ADR-0098.
- To confirm: production compiles only the languages of `ENABLED_LOCALES` (English by default), through a project derived at build time in `frontend/.messages/`; development and tests compile every catalog and the pseudo-locale. Alternative: compile French everywhere and hide it at run time, which would ship the draft and let a French browser pick it. `ENABLED_LOCALES` is in `.env.example`; the frontend reads it at build time only, since no configuration endpoint exists yet.
- To confirm: the pseudo-locale is the tag `en-XA`, generated from English at compile time (accented letters, brackets, padding of 60 % of the letters, placeholders and markup kept). In development the page uses it until the cookie `PARAGLIDE_LOCALE` is set, through `overwriteGetLocale`; tests pick it per call or per test.
- To confirm: the language strategy is cookie, then the browser's language among the compiled languages, then English. The account's setting (ADR-0076) comes first once accounts exist.
- To confirm: the compiled functions go to `frontend/src/lib/paraglide/`, the lowest level, so every level may import them, and Biome, dependency-cruiser and the temporary projects of the rule tests skip the folder.
- To confirm: the hard-coded text rule is two Biome (GritQL) plugins, not a new tool: JSX text containing a letter, and the attributes `title`, `alt`, `placeholder`, `aria-label` and `aria-description` written as a plain string. A string inside `{…}` or in a variable is not seen, and a test sample in a component's text had to become a variable. Exceptions use `// biome-ignore lint/plugin: <reason>`. Alternative: the `eslint` rule Paraglide ships, which adds a second linter.
- To confirm: the catalog check is a Python module of `scripts/` run by `mise run lint`, next to the client freshness check, so `ci_plan.py` needs no change. English is the source: other catalogs must have exactly its messages. For a variant message, the parameters of all its variants are compared as one set, since French needs other plural categories than English.
- To confirm: `messages/languages.json` holds one status per language, `reviewed` or `draft, not reviewed`. English is `reviewed`.
- To confirm: the health page's new texts are an English sentence for each existing line plus two additions, a count of failing checks (the plural) and a link back to the home page (the sentence with a link), so every kind of message the record asks for is used by real code. The page now sits in a router in its test, since it links.
- To confirm: a Vitest case seeing the French and pseudo-locale pages is the test of the acceptance list's "runs in French too". Not built here: an API error with parameters and an unknown code showing a generic message (no error codes exist yet), and a language change persisting after reload (no language selector or account setting yet).
- To confirm: the pre-push hook now runs `pnpm run typecheck` instead of `pnpm exec tsc --noEmit`, so it compiles the messages; the hook tests copy the new files into their temporary repository.

## Findings
- In English, zero takes the plural form (`0 checks`); French takes the singular (`0 vérification`). The tests state both.
- The `docs/default-content.md` and ADR-0076 wording says French stays "disabled" while complete; the build of that is the derived project above, since Paraglide compiles every language of the project it is given.

## Open points
- Not done, for lack of what they need: the language selector and the account setting, the API error messages by code, and the `.po` catalogs and their check (emails arrive later).
- The first compile on a clean checkout needs the network (see the second decision); CI has it, and a Docker image build will need it too.
- A string written inside `{…}` is not seen by the hard-coded text rule; review has to catch it.

## How to check
- From a fresh checkout of the branch: `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test:web`, `mise run build:web`.
- `mise run dev:web`, then open `http://localhost:5173/health`: every text is bracketed and accented (the pseudo-locale). In the browser console, `document.cookie = "PARAGLIDE_LOCALE=en; path=/"` and a reload show English; `fr` shows the French draft.
- Production keeps French out: `pnpm --dir frontend exec vite build` leaves no French text in `frontend/dist/assets`; with `ENABLED_LOCALES=en,fr` the French text is there; `ENABLED_LOCALES=de` fails with "names a language without a catalog".
- A catalog fault: empty `health_title` and rename the parameter of `health_process` in `frontend/messages/fr.json`, then `uv run --locked --project scripts python -m repo_checks.message_catalogs check` names every missing message, the empty one and the mismatch, and exits 1.
- A hard-coded text: write `<h1>Settings</h1>` in a component and `pnpm --dir frontend run lint` fails with the rule's message.
- Not run here: `mise run scan:dependencies` (needs the network) for the two new packages and their dependencies.

## Verification
- `mise run lint` and `typecheck` pass; `mise run build:web` passes and the production bundle holds English only.
- The new checks were seen failing on deliberate faults, each in a test: a missing key, a missing parameter and a misnamed one at `tsc` (TS2339, TS2345, TS2353); a visible text in JSX and in an attribute at Biome; in the catalogs, a missing translation, an empty one, an empty variant, invalid syntax, four parameter or markup mismatches, an extra message, an undeclared language and an unknown status. The same faults written correctly pass in the clean project of the rule tests. The catalog fault of "How to check" was also run by hand and the output was as written there.
- Tests: `mise run test:web` 54 passed (19 new: the messages in English, French and the pseudo-locale, the build's languages, the pseudo-locale function, the page in French and in the pseudo-locale, and five rule cases); the catalog check's 16 tests and the hook tests (16) pass in `scripts/`.
- Red-test gate: not applicable to this unattended task, whose tests were written with the code; the arbiter was not called.
- Review: one round, a correctness and a design reviewer. Two blocking findings were fixed: each compile deleted Paraglide's plugin cache (so no offline fallback), and the text rule missed JSX text on a line of its own (a test now covers it). Also fixed: the production cut-off no longer depends on the mode's name, the pseudo-locale test is anchored, a catalog status message was wrong, the variable `process` was renamed. Left open: the catalog check does not check that markup is balanced or that a plural has its `other` branch; the page shows the API's codes (`ok`, `not_ready`) untranslated; the production and development compiles share one output folder, so running both at once can race; the `// biome-ignore lint/plugin` exception is not covered by a test; `check()` in the catalog module could be split and reads its two settings files without naming a missing one; `i18n.ts` repeats the cookie name and the pseudo-locale tag.
- Tests after the review: `mise run test:web` 55 passed; the catalog and hook tests of `scripts/` 32 passed; the backend's 169 pass.
