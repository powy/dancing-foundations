# AGENTS.md: packages/api-client

The TypeScript client of the API, generated from the committed document `contract/openapi.json` (ADR-0029, ADR-0102, ADR-0120). A workspace member, used as source: no build step.

- `src/generated/` is written by `mise run generate:client` and never edited by hand; Biome skips it and the generator marks its files `// @ts-nocheck`. `mise run lint` fails when it is stale.
- `src/index.ts` is the package's one entry. An application wraps it (the web application's `src/lib/api/` adds the request identifier) and imports it nowhere else.
- Its dependencies are the ones the generated code imports (`@tanstack/react-query`, `zod`); the generator is its development dependency.
