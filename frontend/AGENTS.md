# frontend/AGENTS.md

Rules specific to the frontend. The root [AGENTS.md](../AGENTS.md) comes first: its commands, its rules and the documents it points to apply here too. This file describes what exists; what is not built yet is in the decision records (`docs/adr/`).

## Commands

Run them from the repository root, through `mise` (ADR-0035). They install the dependencies from the lockfile first (`web:install`: `pnpm install --frozen-lockfile`).

| Command | Does |
| --- | --- |
| `mise run dev:web` | Vite's development server with hot reload, on `WEB_PORT` (5173 by default; a busy port is an error) |
| `mise run build:web` | `tsc --noEmit`, then `vite build` into `dist/` |
| `mise run test:web` | Vitest: the component tests and the tests of the rules below |
| `mise run generate:client` | Regenerate `packages/api-client/src/generated/` from the committed document `contract/openapi.json`, never from a backend; after an API change run `mise run generate:contract` first |
| `mise run dev` | The API and the frontend together, after the services are healthy and the database is migrated |
| `mise run lint` | Includes the API client's freshness check, the check of the message catalogs, `biome check` and dependency-cruiser over `src/` |
| `mise run typecheck` | Includes the compilation of the messages, then `tsc --noEmit` |

Add a dependency with `pnpm add --save-exact --filter frontend <package>`: versions are exact in `package.json`, and the one lockfile, at the root, is committed. A dependency that more than one project uses is written once in the `catalog` of the root `pnpm-workspace.yaml` and `catalog:` in each `package.json` (ADR-0102). pnpm refuses what a dependency asks to run at install; `pnpm-workspace.yaml` records the refusals. Do not approve one without a decision (ADR-0028).

## Structure

`src/`, in levels that each use only the ones below (ADR-0003, `docs/architecture.md`): `routes/` → `features/<name>/` → `components/` → `lib/`.

- `routes/`: TanStack Router's file-based routes (ADR-0023). The router plugin writes `routeTree.gen.ts` when Vite runs or builds; it is committed, never edited by hand, and Biome ignores it. A page composes features.
- `features/<name>/`: one folder per feature. A feature never imports another feature: dependency-cruiser refuses it.
- `components/ui/`: shadcn/ui components, copied in and ours to edit (ADR-0042; `components.json` configures the CLI). Shared components use `lib/` only.
- `lib/`: `utils.ts` (`cn`), and `lib/api/`, the API client (ADR-0029). Import from `@/lib/api`: its `index.ts` adds the `X-Request-ID` header to every request and re-exports the SDK functions, the types and the TanStack Query option factories (`healthLivenessOptions`…). The client itself is the workspace package `packages/api-client` (`@app/api-client`), whose `src/generated/` is written by `mise run generate:client` from `contract/openapi.json` and never edited by hand: Biome and dependency-cruiser skip it, and the generator marks its files `// @ts-nocheck`, since its runtime files do not compile under `exactOptionalPropertyTypes`. The SDK parses each response with the generated zod schemas, so an answer that does not match the schema is an error. Commit the regenerated document and folder with the API change: `mise run lint` fails with the files that differ when either is stale.
- **Translation** (ADR-0076, ADR-0098): every visible text is a message. Write it in `messages/en.json` and its French draft in `messages/fr.json` in the same change, then call it as `m.key({ param })` from `@/lib/paraglide/messages`; a missing key, a missing parameter or a misnamed one is a `tsc` error. A plural is a variant message (see `health_failing`); a sentence with a link is a message with `{#link}…{/link}` markup, rendered by `ParaglideMessage` with the link component in `markup`. Translate complete sentences. `messages/languages.json` gives each language's status (French: draft, not reviewed). `src/lib/paraglide/` (the typed functions) and `.messages/` (the project derived for the build) are written by `pnpm run messages`, which `typecheck`, `boundaries` and the Vite plugin run first; they are never committed or edited. Production compiles the languages of `ENABLED_LOCALES` (English by default); development and tests also compile French and the pseudo-locale `en-XA`, which `dev:web` shows until a language is chosen (`document.cookie = "PARAGLIDE_LOCALE=en; path=/"`): a text still in plain English there is written in the code. The first compile on a clean checkout downloads Paraglide's catalog plugin (ADR-0098).
- Account pages (`features/accounts/`): `/signup` asks for a link and says the same thing for every address; `/signup/complete#token=…` reads the token from the fragment (then removes it from the address bar), takes a password and the terms and creates the account, signed in; `/sign-in`; `/sign-out` (a button, since no page yet shows who is signed in); `/forgot-password` asks for a reset link and says the same thing for every address; `/reset-password#token=…` reads the token from the fragment (then removes it from the address bar) and changes nothing until its form is submitted. The version of the terms the page sends is the constant `TERMS_VERSION` of the completion page, equal to the backend's default `APP_TERMS_VERSION`: change both together. `/account/profile` shows the address and the name, asks for an email change (asking for the password again, then retrying, when the API answers `reauthentication_required`) and signs out everywhere; `/account/sign-in-methods` lists the password and the providers and sends the link that changes or adds a password to the account's address. Both read the account through `useAccount` (with `AccountPageFrame`, `TextField` and `HomeLink`, in `components/` since a feature never imports another) and invite a visitor with no session to sign in; the name is shown, not yet changed. The API is behind the release flag `sign_up` for the first two; the pages that need a session are not behind a flag.
- Organization pages (`features/organizations/`, C11): `/o/new` creates an organization and opens its general page; `/o/$organizationId/settings` reads it through the API, shows the caller's role and, for a team organization, renames it, sending the version it displayed in `If-Match`; the personal organization has no form. The form is shown to every role and a `403` is told: the API does not yet say what a role may do. `/o/$organizationId/settings/activity` (`activity-page.tsx`, linked from the general page for an owner) lists the organization's activity newest first with a "Show older activity" button (an infinite query on the API's cursor); it names the caller "You" and any other account "A member", since the log holds identifiers only, and shows an action code it does not know as its code. Leaving, deleting, members and the main page `/o/{organization_id}/` are not built.
- Pages so far: `/health` (`features/health/`) shows the API's liveness and readiness through the client. The development server forwards `/api`, `/healthz` and `/readyz` to the API on `API_PORT` (8000 by default), so the page calls relative addresses, as in production (ADR-0082). A test that calls the API sets the client's base address to an absolute one (`client.setConfig`), which `Request` needs outside a browser, and declares the answers with MSW (below). Import the client only from `@/lib/api`: Biome refuses `@app/api-client` from anywhere else, since a file there sends no request identifier.
- **In production the API serves the built `dist/`** (`APP_FRONTEND_DIRECTORY`, ADR-0082, ADR-0099) under a content security policy that allows this origin only: no inline `<script>` or `<style>`, no `style="…"` in markup, no `eval`, nothing loaded from another host. Setting a style through the DOM (React's `style` prop) is allowed. zod runs with `jitless` (set in `lib/zod-config.ts`, the first import of `main.tsx`): it would otherwise probe for `eval` with `new Function`, which the browser reports as a violation of the policy. The end-to-end suite fails on any such report (ADR-0101). Fingerprinted files in `dist/assets/` are cached for a year, so never rely on a file outside `assets/` keeping its name.
- `query-client.ts` and `router.ts` build the TanStack Query client and the router; `main.tsx` is the one place that mounts them. A test builds its own client and, for the router, a memory history.
- The `@/` import alias means `src/`.

## What the tools enforce

| Rule | Tool |
| --- | --- |
| Strict TypeScript, no implicit `any`, no unchecked index access | `tsc --noEmit` (TypeScript 6: dependency-cruiser does not read the native TypeScript 7 yet) |
| Hook dependencies, unawaited and misused promises, import cycles, TanStack Query keys and options | Biome (`useExhaustiveDependencies`, `noFloatingPromises`, `noMisusedPromises`, `noImportCycles`, the `useTanstackQuery…` rules) |
| The global `fetch` outside `src/lib/api/`; `axios`; `moment`, `dayjs`, `date-fns`, `luxon` | Biome (`noRestrictedGlobals`, `noRestrictedImports`; ADR-0047) |
| A feature importing another feature or a route, a shared component importing a feature, `lib/` importing an upper level, import cycles, undeclared packages | dependency-cruiser (`.dependency-cruiser.cjs`) |
| A visible text written in the code: JSX text with a letter, or `title`, `alt`, `placeholder`, `aria-label`, `aria-description` as a plain string. A proper name or a text written by people is the one exception: `// biome-ignore lint/plugin: <reason>`. A string inside `{…}` is not seen | Biome plugins (`biome-plugins/*.grit`) |
| A missing, extra or empty message, invalid JSON, mismatched parameters between catalogs, an undeclared language | `repo_checks.message_catalogs`, in `mise run lint` |
| Formatting and import order | Biome, applied by the `pre-commit` hook to the staged files |

`tests/rules.test.ts` writes a small project for each rule, with a deliberate fault, and runs the real tool on it: a rule that stops being enforced fails a test. A new rule adds its case there, with the fault it must refuse, next to the clean case that every tool must accept.

Biome's TanStack Query rules are in its `nursery` group: an upgrade of Biome can rename or change them, and the tests above show it.

## Tests

Vitest with Testing Library, in jsdom (ADR-0033). A test builds its own `QueryClient`; nothing is shared between tests. `tests/setup.ts` adds the DOM matchers, cleans up after each test and stubs `window.scrollTo`, which jsdom lacks. It also starts MSW's server (`tests/server.ts`) with `onUnhandledFrame: "error"` and resets its handlers after each test: a test declares the API's answers with `server.use(http.get("*/healthz", …))`, and a call no handler answers fails the test.
