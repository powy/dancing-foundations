# ADR-0098: How the frontend builds its translations

- **Status:** Proposed
- **Date:** 2026-12-12
- **Topic:** Frontend
- **Related:** completes ADR-0076 (translation) and ADR-0029 (generated code)

## Context

ADR-0076 chooses Paraglide JS, whose messages compile to typed functions that are not committed, and asks for French kept as a disabled draft, a pseudo-locale in development and tests, and a check of the catalogs. Building it showed four things the record does not settle:

- The current major version of `@inlang/paraglide-js` is 3 (the record was written against 2.21; the typed functions, the Vite plugin and the catalog format of version 2 are unchanged).
- The compiler reads the catalog format through a plugin that it downloads, by address, each time it compiles, and keeps a copy in the project's cache to fall back on.
- The compiler compiles every language of its project: the committed project cannot both list the French draft for the tests and leave it out of what users receive.
- The typed functions must exist before `tsc`, the tests, the boundary check and the hooks read them.

## Decision

- **Version 3 of `@inlang/paraglide-js` and version 1 of `@inlang/paraglide-js-react`** (the markup adapter ADR-0076 names), both pinned exactly like every dependency (ADR-0028).
- **The plugin is the catalog-format plugin at a pinned version**, loaded by Paraglide from the address in `frontend/project.inlang/settings.json`. Its cache is not committed. The build therefore needs the network once per clean checkout.
- **A derived project.** `frontend/tools/messages-project.ts` reads the committed project and writes the one to compile into `frontend/.messages/` (not committed). Production compiles the languages of `ENABLED_LOCALES` (English by default; a language without a catalog, or a list without English, is an error). Development and tests compile every language with a catalog and add the pseudo-locale `en-XA`, generated from the English catalog by `frontend/tools/pseudo.ts`.
- **One compile command**, `pnpm run messages`, runs before `tsc` (`typecheck`), before the boundary check, and by the Vite plugin for `dev:web`, the build and Vitest. The pre-push hook runs `typecheck`, so it compiles too. The output is `frontend/src/lib/paraglide/`, not committed.
- **Visible text in the code** is refused by two Biome plugins (JSX text with a letter, and the attributes `title`, `alt`, `placeholder`, `aria-label` and `aria-description` written as a plain string). They do not see a string in an expression; review does.
- **The catalogs** are checked by `repo_checks.message_catalogs` in `mise run lint`: a missing, extra or empty message, invalid syntax, a parameter or markup mismatch, and a language without a declaration or a status in `frontend/messages/languages.json`.

## Alternatives considered

- **Version 2.** The version the record names, still published; not chosen because a new foundation should start on the current major, and the record's reasons (typed functions, no provider) hold in version 3.
- **Vendoring the plugin** (a copy of its file in the repository, referenced by a `data:` address). It removes the download but commits minified third-party code that nothing updates. Kept as the answer if the download becomes a problem.
- **Committing the compiled output**, like the API client. It would remove the compile step from every path, but the output changes with every message and with the compiler's version, and ADR-0076 already says it is rebuilt.
- **Listing every language in the committed project and hiding the disabled ones at run time.** The French draft would then ship to every user and be picked by a French browser.

## Consequences

- A disabled language is absent from what users receive until its review is done and `ENABLED_LOCALES` names it; its catalog is still checked and compiled for the tests.
- The compile depends on the network for the plugin on a clean checkout; offline, the cached copy is used.
- A new language adds its catalog, its line in `settings.json` and its status, in one change.
