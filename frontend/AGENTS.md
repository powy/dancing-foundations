# frontend/AGENTS.md

Rules specific to the frontend. The root [AGENTS.md](../AGENTS.md) comes first: its commands, its rules and the documents it points to apply here too. This file describes what exists; what is not built yet is in the decision records (`docs/adr/`).

## Commands

Run them from the repository root, through `mise` (ADR-0035). They install the dependencies from the lockfile first (`web:install`: `pnpm install --frozen-lockfile`).

| Command | Does |
| --- | --- |
| `mise run dev:web` | Vite's development server with hot reload, on `WEB_PORT` (5173 by default; a busy port is an error) |
| `mise run build:web` | `tsc --noEmit`, then `vite build` into `dist/` |
| `mise run test:web` | Vitest: the component tests and the tests of the rules below |
| `mise run generate:client` | Regenerate `src/lib/api/generated/` from the API's schema (`python -m app.export_openapi`: no database or service needed) |
| `mise run dev` | The API and the frontend together, after the services are healthy and the database is migrated |
| `mise run lint` | Includes the API client's freshness check, `biome check` and dependency-cruiser over `src/` |
| `mise run typecheck` | Includes `tsc --noEmit` |

Add a dependency with `pnpm add --save-exact --dir frontend <package>`: versions are exact in `package.json`, and the lockfile is committed. pnpm refuses what a dependency asks to run at install; `pnpm-workspace.yaml` records the refusals. Do not approve one without a decision (ADR-0028).

## Structure

`src/`, in levels that each use only the ones below (ADR-0003, `docs/architecture.md`): `routes/` → `features/<name>/` → `components/` → `lib/`.

- `routes/`: TanStack Router's file-based routes (ADR-0023). The router plugin writes `routeTree.gen.ts` when Vite runs or builds; it is committed, never edited by hand, and Biome ignores it. A page composes features.
- `features/<name>/`: one folder per feature. A feature never imports another feature: dependency-cruiser refuses it.
- `components/ui/`: shadcn/ui components, copied in and ours to edit (ADR-0042; `components.json` configures the CLI). Shared components use `lib/` only.
- `lib/`: `utils.ts` (`cn`), and `lib/api/`, the API client (ADR-0029). Import from `@/lib/api`: its `index.ts` adds the `X-Request-ID` header to every request and re-exports the SDK functions, the types and the TanStack Query option factories (`getLivenessOptions`…). `lib/api/generated/` is written by `mise run generate:client` from the application's schema and never edited by hand: Biome and dependency-cruiser skip it, and the generator marks its files `// @ts-nocheck`, since its runtime files do not compile under `exactOptionalPropertyTypes`. The SDK parses each response with the generated zod schemas, so an answer that does not match the schema is an error. Commit the regenerated folder with the API change: `mise run lint` fails with the files that differ when it is stale.
- Pages so far: `/health` (`features/health/`) shows the API's liveness and readiness through the client. The development server forwards `/api`, `/healthz` and `/readyz` to the API on `API_PORT` (8000 by default), so the page calls relative addresses, as in production (ADR-0082). A test that calls the API sets the client's base address to an absolute one (`client.setConfig`), which `Request` needs outside a browser, and declares the answers with MSW (below). Import the client only from `@/lib/api`: Biome refuses `lib/api/generated/` from anywhere else, since a file there sends no request identifier.
- `query-client.ts` and `router.ts` build the TanStack Query client and the router; `main.tsx` is the one place that mounts them. A test builds its own client and, for the router, a memory history.
- The `@/` import alias means `src/`.

## What the tools enforce

| Rule | Tool |
| --- | --- |
| Strict TypeScript, no implicit `any`, no unchecked index access | `tsc --noEmit` (TypeScript 6: dependency-cruiser does not read the native TypeScript 7 yet) |
| Hook dependencies, unawaited and misused promises, import cycles, TanStack Query keys and options | Biome (`useExhaustiveDependencies`, `noFloatingPromises`, `noMisusedPromises`, `noImportCycles`, the `useTanstackQuery…` rules) |
| The global `fetch` outside `src/lib/api/`; `axios`; `moment`, `dayjs`, `date-fns`, `luxon` | Biome (`noRestrictedGlobals`, `noRestrictedImports`; ADR-0047) |
| A feature importing another feature or a route, a shared component importing a feature, `lib/` importing an upper level, import cycles, undeclared packages | dependency-cruiser (`.dependency-cruiser.cjs`) |
| Formatting and import order | Biome, applied by the `pre-commit` hook to the staged files |

`tests/rules.test.ts` writes a small project for each rule, with a deliberate fault, and runs the real tool on it: a rule that stops being enforced fails a test. A new rule adds its case there, with the fault it must refuse, next to the clean case that every tool must accept.

Biome's TanStack Query rules are in its `nursery` group: an upgrade of Biome can rename or change them, and the tests above show it.

## Tests

Vitest with Testing Library, in jsdom (ADR-0033). A test builds its own `QueryClient`; nothing is shared between tests. `tests/setup.ts` adds the DOM matchers, cleans up after each test and stubs `window.scrollTo`, which jsdom lacks. It also starts MSW's server (`tests/server.ts`) with `onUnhandledFrame: "error"` and resets its handlers after each test: a test declares the API's answers with `server.use(http.get("*/healthz", …))`, and a call no handler answers fails the test.
