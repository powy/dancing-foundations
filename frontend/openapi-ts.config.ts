import { defineConfig } from "@hey-api/openapi-ts";

// The input and the output folder come from the command line: `mise run generate:client`
// runs it through `scripts/src/repo_checks/api_client.py`, which the freshness check also uses.
// The SDK parses every response with the generated zod schemas, so data is parsed at the
// boundary (AGENTS.md, rule 3).
export default defineConfig({
  plugins: [
    "@hey-api/client-fetch",
    "@hey-api/typescript",
    { name: "@hey-api/sdk", validator: true },
    "zod",
    { name: "@tanstack/react-query", queryOptions: true },
  ],
});
