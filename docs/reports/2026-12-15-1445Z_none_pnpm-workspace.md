# build(tooling): add the root pnpm workspace and move the API client to packages/api-client

- **Task ID:** 2026-12-15-1445Z_none_pnpm-workspace
- **Spec / slice:** none (ADR-0102; the workspace slice that CTR-S1 may do early, docs/specs/CTR-backend-neutral-contract.md)
- **Ticket:** none
- **PR:** none yet · Stack: 26 of 66 on build/services-and-roles, base feat/contract-openapi
- **Feature flag:** none

## Context
The web application and the end-to-end suite were two separate pnpm projects, each with its own lockfile and workspace file. They become one pnpm workspace at the repository root (ADR-0102): one `pnpm-workspace.yaml` listing `frontend`, `e2e` and `packages/api-client` by name, one `pnpm-lock.yaml`, a root `package.json` carrying the `packageManager` field, and a catalog for the versions more than one project uses (`@biomejs/biome`, `@tanstack/react-query`, `@types/node`, `typescript`, `zod`) with `catalogMode: strict`. The allow-list of refused install scripts and the two security overrides move to the root file and hold for every member.

The generated API client leaves the web application for its own package, `packages/api-client` (`@app/api-client`), used as source with no build step. It holds the generator, its configuration and `src/generated/`; the generated files are byte-identical to before. The web application keeps `src/lib/api/`, which now wraps the package and adds the request identifier, and Biome refuses an import of the package from anywhere else, as it did for the generated folder. `mise run setup` and the install tasks make one workspace install; tasks call `pnpm --filter`. The image build copies the manifests of every member and installs with a filter on the web application and what it depends on. `ci_plan.py` sends the root workspace files and `packages/` to the web application's jobs.

## Decisions made during the work
- To confirm: the package is named `@app/api-client`. ADR-0102 names the folder `api-client` only; a scoped name keeps it clear of any registry package. Alternative: a plain `api-client`. Cheap to rename.
- To confirm: the package exports its source (`"exports": "./src/index.ts"`) and has no build, since ADR-0102 lists "a compiled package" as a reason to revisit. Vite, Vitest and `tsc` of the web application read it as source.
- To confirm: the catalog holds the five dependencies that two or more members use today; `catalogMode: strict` is on as the ADR says. Dependencies used by one member stay exact versions in its `package.json`. The ADR's other catalog entries (`react`, the `nest` entry, the translation library) wait for the projects that need them.
- To confirm: the single-install tasks. `e2e:install` is removed and `web:install` is now `pnpm install --frozen-lockfile` at the root, so it installs the end-to-end suite too; the ordering workaround between the two installs (`wait_for`) is no longer needed. `lint` and `typecheck` also run the package's Biome and `tsc`.
- To confirm: `packages/api-client/openapi-ts.config.ts` is not type-checked (the `tsconfig.json` includes `src` only), as it was not under `frontend/`. Its types do not accept the form the generator's documentation uses with a command-line input.
- To confirm: dependency-cruiser excludes `packages/api-client/` the way it excluded `src/lib/api/generated/`, since the generated runtime files import each other in cycles.
- To confirm: the hooks' tests now run `pnpm install --frozen-lockfile --prefer-offline` in their temporary repository instead of linking this checkout's `node_modules`. With a workspace, pnpm reinstalled in the copy and rewrote the links of the checkout's own installed folders, which broke the checkout. A real install hard-links from the store.
- To confirm: `package.json` and `pnpm-lock.yaml` of the root are in the web application's CI rules rather than "every job", since no other Node project exists yet; each later project adds its rule (ADR-0102, rule 8).

## Findings
`pnpm install` (and `pnpm exec`) in a directory whose `node_modules` is a link to another checkout's reinstalls through the link; any test or tool that links installed folders must not do it with a workspace.

## Open points
The ADR is still `Proposed`. Only the `frontend` stage of the image was built here (it succeeds); the full image test (`mise run test:image`) and `mise run e2e` need Docker and the network and are left to CI. `packages/api-client` has no unit test of its own: its content is generated and checked by the freshness check.

## How to check
From a fresh checkout of the branch:
1. `mise run setup` (or `mise run web:install`): one install for the workspace, from the single lockfile.
2. `mise run lint`, `mise run typecheck`, `mise run test:web`, `mise run test:unit`.
3. `mise run generate:client`, then `git status`: no file changes in `packages/api-client/src/generated/`.
4. `docker build --file infra/Dockerfile --target frontend .` builds the web application from the workspace with a frozen install; `mise run build:image` and `mise run test:image` build and test the whole image.

## Verification
- `mise run lint`: passes (Ruff, import contracts, workflow scan, Biome for the web application, the suite and the package, boundaries, contract and client freshness, catalogs).
- `mise run typecheck`: passes for mypy and `tsc` of the three Node projects.
- `mise run test:web`: 55 tests pass, including the rule tests, where the fault for the old generated-folder import is now an import of `@app/api-client`.
- `mise run test:unit`: the scripts' tests pass after the fixes above (the two failures of the first run were the hook tests and the lockfile-scan test, which saw the untracked root lockfile); the hooks tests and the security-scan tests were re-run after the final change: 34 pass.
- The regenerated client is identical to the committed one. `docker build --target frontend` of `infra/Dockerfile` succeeds with the frozen filtered install.
- Red-test gate: not applicable; no new behavior, existing tests were moved to the new layout.
- Review: run by the author only against the checklist of ADR-0102 rules 1, 2, 5, 7, 8, 9 and 10; a test compares the root `packageManager` field with the pnpm that `mise.toml` pins (rule 7).
