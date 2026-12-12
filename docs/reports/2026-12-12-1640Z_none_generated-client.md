# feat(frontend): generate the API client, check it is fresh and add the health page

- **Task ID:** 2026-12-12-1640Z_none_generated-client
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 11 of 17 on build/services-and-roles, base feat/frontend-skeleton
- **Feature flag:** none

## Context
The frontend now calls the API through a client generated from its OpenAPI schema (ADR-0029). `python -m app.export_openapi` writes the schema from the imported application, with sorted keys and no database or service. `mise run generate:client` runs the pinned `@hey-api/openapi-ts` on it and writes the types, the SDK, the zod schemas and the TanStack Query options into `frontend/src/lib/api/generated/`, which is committed and never edited by hand. The SDK parses each response with the zod schemas. `mise run lint` makes the client again in a temporary folder and fails, naming the files, when it differs from the committed one, so a schema change without regeneration turns CI red.

`@/lib/api` is the one entry point: it adds an `X-Request-ID` header (a UUID, which the API keeps) to every request. A new `/health` page shows the API's liveness and readiness through the client. `mise run dev` migrates the development database and runs the API and the frontend together; the frontend's development server forwards `/api/`, `/healthz` and `/readyz` to the API on `API_PORT` (8000 by default), so the page calls relative addresses as in production. Biome refuses imports from the generated folder anywhere but `lib/api`, and frontend tests declare the API's answers with MSW (ADR-0033).

## Decisions made during the work
- To confirm: `@hey-api/openapi-ts` 0.99.0, `zod` 4.6.7 and `msw` 3.0.10 are added at exact versions. ADR-0029 names the generator and its zod schemas, and ADR-0033 names MSW; no record pins a version.
- To confirm: the generator's own runtime files do not compile under the project's `exactOptionalPropertyTypes`, so the generation step writes `// @ts-nocheck` at the top of every generated file, and Biome and dependency-cruiser skip the folder (the generated files import each other in a cycle). Alternative: turn `exactOptionalPropertyTypes` off for the whole project, which weakens the code we write. The freshness check keeps the generated code identical to the generator's output.
- To confirm: the client is generated from the application's schema directly, and no `openapi.json` is committed. Alternative: commit the schema as well and diff it; this adds a second file to keep in step.
- To confirm: the freshness check is a step of `mise run lint`, not a separate CI job, so the existing `lint` job already runs for every backend, frontend and `scripts/` change and `ci_plan.py` needs no change. It needs Node and the backend environment, which that job installs.
- To confirm: the health page is a public route, `/health`, next to the reserved `/healthz` and `/readyz` addresses of the API. It shows "not_ready" when `/readyz` answers 503 with its body, and "not answering" for a network failure or an answer that does not match the schema.
- To confirm: the page's text is written directly in the code, which AGENTS.md rule 13 forbids, because Paraglide is not installed yet (ADR-0076). The strings move to the catalog, with their French draft, when the translation arrives.
- To confirm: a development-only `API_PORT` (default 8000, in `.env.example`) sets both the port of `mise run dev:api` and the proxy target. The production entry point keeps `APP_PORT`; the two could be unified later.
- To confirm: `mise run dev` depends on `migrate`, since the API refuses to start on a database that is behind (ADR-0080). It starts no worker: none exists.
- To confirm: a review round was run with two reviewers (correctness, design); the risk reviewer was not needed, since no authentication, permission, database or contract changed. One blocking finding (frontend tests replaced `fetch` instead of using MSW, against ADR-0033) was fixed. Minor findings fixed: the schema export's error output is shown, the freshness check no longer hides a failed delete and its commands have a timeout, a request identifier is made without `crypto.randomUUID` outside a secure context, the proxy key is `/api/` and `API_PORT` is validated, a test requires an explicit `operation_id` on each route, the generator script's exit codes and its marking step are tested.

## Open points
- The generated client is not checked for semantic drift (ADR-0029's limit): only that it equals what the current schema generates.
- The request-identifier interceptor is the one place a CSRF header interceptor will be added (implementation checklist, ADR-0018) when the first unsafe request exists.
- Minor review findings left: `addRequestId` mutates the request it returns; the older bare-environment import test in `test_application.py` overlaps the new export test; `mise run dev` stopping both processes when one fails was not checked (Ctrl-C was seen to stop both).

## How to check
- From a fresh checkout of the branch: `mise run lint` (includes the freshness check), `mise run typecheck`, `mise run test:unit`, `mise run test:web`, `mise run build:web`.
- `mise run dev`, then open `http://localhost:5173/health`: both lines show the API's status. `curl -i -H "X-Request-ID: from-the-page-1234" http://localhost:5173/healthz` returns that identifier in the same header.
- The freshness check on a deliberate fault: add `deliberate_fault: str = "x"` to `Liveness` in `backend/src/app/core/health.py`, and `mise run lint` fails with `changed: types.gen.ts` and `changed: zod.gen.ts` and the message to run `mise run generate:client`; `mise run generate:client` makes it pass again.
- Not run here: `mise run scan:dependencies` (needs the network) for the three new packages.

## Verification
- `mise run lint`, `typecheck` and `build:web` pass; the freshness check was seen failing on the deliberate fault above (two files named) and passing once the fault was removed. `mise run dev` was run: `/healthz` and `/readyz` answer through the frontend's port, with the identifier echoed.
- Tests: `mise run test:unit` 169 passed; `mise run test:web` 35 passed. The new ones are the page's five tests with MSW, the identifier's two, the schema export's determinism, the operation identifiers, the freshness script's six, and one Biome rule case for the generated folder.
- Review: one round, two reviewers; no blocking finding open (see the last decision).
