# feat(frontend): add the frontend skeleton with Biome, tsc and dependency-cruiser

- **Task ID:** 2026-12-12-1600Z_none_frontend-skeleton
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 10 of 17 on build/services-and-roles, base feat/feature-flags
- **Feature flag:** none

## Context
The repository gets its frontend: a single-page application on Vite and React with TanStack Router (file-based routes) and TanStack Query, Tailwind, a first shadcn/ui component, TypeScript in strict mode, and Vitest with Testing Library (ADR-0021 to ADR-0028, ADR-0033, ADR-0042). Node and pnpm are pinned in `mise.toml`; `mise run dev:web`, `build:web` and `test:web` run the server, the build and the tests, and `mise run lint` and `typecheck` now include the frontend. `frontend/AGENTS.md` describes the commands, the levels of `src/` and what each tool enforces.

Biome lints and formats, with the rules ADR-0027 asked to verify: hook dependencies, unawaited and misused promises, import cycles, the TanStack Query rules, no global `fetch` outside `src/lib/api/`, no `axios` and no date library (ADR-0047). dependency-cruiser enforces the levels of ADR-0003 (routes, features, components, lib), no import between features, no import of the application root by a level, no cycle. A Vitest file writes a small project for each rule with a deliberate fault and runs the real tool on it, next to a clean project that every tool must accept. A pre-commit hook formats and lints the staged frontend files, a pre-push hook runs `tsc`, and CI gains a `web` job (build and tests) planned for any change under `frontend/`.

## Decisions made during the work
- To confirm: Node is pinned at 24.24.0, the long-term-support line shown in ADR-0035's sample, not 26.15.0.
  Why: every pinned frontend tool supports 24, and 26.15.0 was not tried further. Alternative: 26.15.0; the change is one pin. Logged in the agent-log.
- To confirm: TypeScript is pinned at 6.0.3, not 7.0.2.
  Why: dependency-cruiser 18.9.1 supports TypeScript below 7.0 or from 7.1, and warns that with 7.0 it misses TypeScript imports. Alternative: 7.0.2 with a blind boundary check. The pin moves once dependency-cruiser supports 7.x.
- To confirm: pnpm is 12.29.0 (the sample of ADR-0035 shows 10.20.0), and the install scripts ("skills") of the two TanStack router packages are refused in `frontend/pnpm-workspace.yaml`. Dependencies are written without a range (`savePrefix: ""`).
- To confirm: the decision check of ADR-0027 passes: Biome 2.6.10 has every rule the project needs, the TanStack Query ones included. They are in its `nursery` group and are not turned on by the `tanstackQuery` domain, so each is enabled by name as an error. A Biome upgrade may rename them; the rule tests show it. `noJsxLiterals` (hard-coded visible text, ADR-0076) exists too and is left off until the translation work gives the text somewhere to go.
- To confirm: ADR-0094 gains two accepted licenses, Blue Oak Model License 1.0.0 (two packages) and the Unlicense (one), both permissive. `caniuse-lite` (CC-BY-4.0 browser data, read by build tools, absent from the built frontend) gets a dated exception until 2027-03-12 instead of a place in the list, which holds software licenses.
- To confirm: ADR-0095 lists `javascript-typescript` among the CodeQL languages, and the matrix and its test follow, as the record planned for the arrival of the frontend.
- To confirm: the CI plan sends a change under `frontend/` to `lint`, `typecheck`, `unit` and `web`. `unit` is included because the unit tests of the git hooks run the frontend's Biome and `tsc` on a copy of its configuration, and `test:unit` therefore depends on `web:install`.
- To confirm: the home page renders an empty `main` landmark and the shared button's test passes its own text, since no visible text may be written in code before Paraglide arrives. `index.html` keeps a placeholder title.
- To confirm: the development server port is read from `WEB_PORT` (default 5173, documented in `.env.example`, a malformed value refused, a busy port an error).
- To confirm: `package.json` has neither `packageManager` nor `engines`, so versions come from `mise.toml` only.
- To confirm: the hook tests link the checkout's installed `frontend/node_modules` into their temporary repository instead of installing there.
- To confirm: one review round was run. All three reviewers' points were applied except those listed under open points.

## Open points
- The query client has no retry at all until ADR-0024's policy (none on a 4xx answer) is implemented with the API client; the test uses the same factory, so tests have no retry only because of that.
- Nothing tests that a later change keeps pnpm's refusal of install scripts, nor that the dependency scan reads the whole of `pnpm-lock.yaml` (it reports 276 packages, which shows it does today).
- `components.json` points shadcn's hooks alias at `@/lib`; where hooks live is not decided.
- `no-non-package-json` in dependency-cruiser cannot be shown failing: pnpm only exposes declared packages, so an undeclared import is reported as unresolvable, which has its own case.
- `index.html` holds a literal title and language.

## How to check
- From a fresh checkout of the branch: `mise run lint`, `mise run typecheck`, `mise run test:web` (27 tests), `mise run build:web`, `mise run test:unit`, `mise run scan:dependencies` (needs the network).
- `mise run dev:web` serves the page on `http://localhost:5173/`.
- A fault, by hand: add `src/features/a/index.ts` with `export const load = () => fetch("/api");` and `mise run lint` fails on `noRestrictedGlobals`; make it import `../b` (a second feature) and it fails on `feature-imports-feature`; `export const n: number = "x";` fails `mise run typecheck` with TS2322.

To verify on GitHub: the `web` job and the three CodeQL language jobs run and pass; the `checks` job stays green with the new job; open pull requests need a new CodeQL run for the `javascript-typescript` category.

## Verification
- `mise run lint`, `mise run typecheck`: pass. `mise run test:web`: 2 files, 27 tests pass (the application, and 25 rule cases plus the clean-project cases). `mise run build:web`: passes. `mise run test:unit`: 167 pass (scripts and backend). `mise run scan:dependencies`: no vulnerability, licenses accepted. A fresh clone of the branch passes lint, typecheck, test:web and build:web.
- Each new check was seen failing on a deliberate fault: the rule tests above, plus a fault in the real project that `mise run lint` (global `fetch`, cross-feature import) and `mise run typecheck` (TS2322) refused with exit 1; the hook tests show a Biome fault stopping a commit and a type error stopping a push.
- Red-test gate: not applicable; the tests were written with the checks they prove.
- Review: three reviewers (correctness, design, risk). One blocking finding, shared by two of them: a frontend-only change did not start the unit job although the hook tests read the frontend; accepted and fixed in the last commit. Minor findings were applied except those under open points. No re-review was run on the fixes beyond the checks above.
