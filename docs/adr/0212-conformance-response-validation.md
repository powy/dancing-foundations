# ADR-0212: The conformance suite validates responses with Ajv, against the committed document

- **Status:** Proposed
- **Date:** 2026-12-15
- **Topic:** Testing
- **Related:** completes ADR-0124 (rule 3: one request wrapper validates every response against the committed document), CTR-R26

## Context

ADR-0124 asks the suite's request wrapper to check every response against `contract/openapi.json`: the status is declared, the body is valid for its schema, an error is a problem document with a listed code. The document is OpenAPI 3.1, so its schemas are JSON Schema 2020-12 with `$ref` into `#/components/schemas`. The generated client's Zod schemas (ADR-0029) describe the success bodies the web application reads: they are made from the same document, so they cannot reveal a handler that contradicts it, and they do not cover the declared error bodies.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **Ajv, its 2020-12 build, compiling the schemas of the document itself (chosen)** | Reads the committed file as it is: nothing generated stands between the document and the check; the reference validator of the JavaScript ecosystem; supports `$ref` into `components` | One more development dependency, of the suite only |
| The generated Zod schemas | No new dependency | Made from the document by a tool under test; no error bodies; a schema the generator drops is a schema never checked |
| A validator written for the suite | No dependency | A second reading of JSON Schema, to maintain, and wrong where the standard is subtle (`anyOf` with null, `additionalProperties`) |

## Decision

- The suite's wrapper compiles the schemas of `contract/openapi.json` with `ajv/dist/2020` and validates every response with them. Formats are not asserted (the document's `format` words describe, and ADR-0063's instants have a stricter rule the cases check by pattern).
- The same validator checks the `params` of an error against the schema of its code in `contract/problem-codes.json`.
- Ajv is a development dependency of `conformance/` only, at an exact version (ADR-0028).

## Consequences

- A contract change that a handler does not follow fails the suite at the first request that shows it.
- A keyword Ajv does not know fails the compilation loudly (strict mode stays on for the document's schemas), so a generator change that adds one is seen at once.

**Depends on:** ADR-0028, ADR-0029, ADR-0120, ADR-0124.
