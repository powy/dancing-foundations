# ADR-0155: Validation and OpenAPI in the Nest.js backend: zod schemas on the route parameters, the document written by `@nestjs/swagger`

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decisions NEST-D10, NEST-D26, NEST-D27. The role Pydantic plays in ADR-0006; implements ADR-0060 to ADR-0064, ADR-0067, ADR-0068 and ADR-0083 in TypeScript; feeds the comparison of ADR-0120, the shared record that holds the rules common to every backend (what the contract is, how documents are compared, the names)

**What is decided.** Which library describes and checks the data that enters and leaves the Nest.js backend, and how the OpenAPI document is produced from it. Every route depends on this choice, and the document it produces must give the same generated client as the committed contract (ADR-0120).

Versions were read on 2026-12-14.

| Option | Pros | Cons |
| --- | --- | --- |
| **zod 4, given to NestJS 12's own `schema` option; `@nestjs/swagger` 12 writes the document (chosen)** | NestJS 12 accepts a schema directly on `@Body()`, `@Query()` and `@Param()` and validates with a built-in pipe; `@nestjs/swagger` 12 reads the same schemas, with no extra package; zod is already the repository's validation library (ADR-0025) and the form the generated client's schemas take (ADR-0029); absent and `null` are distinct (`.optional()`, `.nullable()`), which PATCH needs (ADR-0062); strict objects refuse unknown fields (ADR-0061); one schema gives the runtime check and the static type; zod 4 writes JSON Schema itself | `@nestjs/swagger` writes OpenAPI 3.0 by default, where the contract is 3.1: it must be set to 3.1 and the schemas asked for the 3.1 form (rule 10); zod's error codes are not the contract's, so a mapping is written (as for Pydantic) |
| `class-validator` with `class-transformer` (NestJS's long-standing default) | What most existing NestJS code and tutorials use | `class-transformer`'s last release is from November 2021, with more than 200 open issues; decorated classes, with `undefined` and `null` hard to tell apart; types and rules are written twice (the property's type and its decorators) |
| `nestjs-zod` 5 (DTO classes created from zod schemas) | The usual way before NestJS 12; can clean the document to OpenAPI 3.1 | Does not declare NestJS 12 in its supported versions; a wrapper around what NestJS now does itself |
| TypeBox 1.4 | Schemas are JSON Schema, so the document is exact by construction; fast | Not the repository's library; its NestJS bridge (`nestjs-typebox`) is stale |
| Valibot 1.6 or ArkType 3 | Also accepted by NestJS's `schema` option | No advantage here over the library the applications already use |
| Nestia with typia (validation generated from TypeScript types by a compiler plugin) | The fastest; no schema to write | A compiler transform tied to TypeScript's programmatic API, which TypeScript 7 changes; small community |
| Contract-first: schemas generated from the reference document | No drift | See ADR-0120: a project that keeps only this backend loses the ability to produce its contract |

**Justification.** NestJS 12 removed the reason for the older answers: the framework and its OpenAPI module now take a zod schema as they once took a decorated class. Using the repository's own validation library on both sides of the API means one way to describe data in TypeScript, for people and for agents.

**Rules.**

1. **One schema file per feature** (`<feature>.schemas.ts`): request bodies, query parameters, responses. Field names are snake_case (ADR-0064). Schemas are never the table definitions (ADR-0008).
2. **Every schema that appears in the document has an explicit name**, the one the committed contract uses, and every route an explicit `operationId` of the form `<resource>_<action>` (ADR-0120). `@nestjs/swagger`'s default (`Controller_method`) is overridden by one `operationIdFactory`. A test fails on an unnamed component or operation.
3. **Request objects are strict.** An unknown field or query parameter is a `422` (ADR-0061). Documents read back from the database keep unknown fields (ADR-0016): two different schemas, as in the base.
4. **Responses are checked too.** A serializer interceptor validates what a handler returns against its declared schema in tests and in development; in production it only serializes. A response that fails its schema is a server error (ADR-0083).
5. **Shared field types, in `core/`**, so each format is written once (ADR-0063): `instant` (accepts any offset, refuses a missing one, gives a `Temporal.Instant`, writes UTC with six digits; ADR-0159), `plainDate`, `decimalString`, `bigIntString`, `uuid`.
6. **Errors come from the registry.** The built-in validation pipe is replaced by one that turns zod's issues into the contract's field errors: a location, a public code and the parameters allowed for that code, through an explicit mapping. zod's messages, the received value and any other detail are never copied (ADR-0083). An issue with no mapping becomes the fallback code. Codes are named by constraint (`string_too_long`), not by zod's issue type. The location is the source then the field path (`["body", "title"]`). The codes, statuses and parameter schemas are generated from `contract/problem-codes.json` (ADR-0120), the codes for malformed JSON, unsupported media type and unknown query parameter included, and a `problem(code, params)` helper is typed from it, so a wrong parameter is a compile error.
7. **Each route declares its problems.** A small decorator lists the business codes a route can answer; it writes them into the document in the form the reference uses, and the test of ADR-0083 compares the errors really returned with the declared ones.
8. **The contract helpers are written once, in `core/`**, each with the tests the base names:
   - *Cursor pagination* (ADR-0060): encode and strictly parse the cursor, bind it to endpoint, organization, ordering and filters; a page schema factory.
   - *Sorting and filters* (ADR-0061): a declaration per endpoint giving the enumeration of orderings and, for each, its columns; the test that every ordering uses an index.
   - *Merge patch* (ADR-0062): extract what was sent, merge recursively, validate the whole, write with the version check. Patch schemas declare every field optional and nullable; `null` on a required field is refused by a rule, not by the type.
   - *ETag and `If-Match`* (ADR-0067): a strong quoted tag written, the weak form accepted, `428` and `412`.
   - *Idempotency keys* (ADR-0068): the key row inserted in the unit of work, bound to account, method, route and body fingerprint.
9. **The document is produced by a command** (`node dist/cli.js openapi`), from the assembled application, without listening on a port. It does not depend on configuration or flags (ADR-0089). The same command writes the operator document from the backoffice assembly (`openapi --operator`), with the extensions `x-operator-capability` and `x-operator-operation` set by `@ApiExtension` (ADR-0190).
10. **OpenAPI 3.1, then the shared normalization.** `@nestjs/swagger` is set to write OpenAPI 3.1, and zod's JSON Schema output is asked for the matching form, so a nullable field is written as the contract writes it. The shared normalization step of ADR-0120 (canonical form of nullable fields; descriptions, summaries, titles and examples removed; `x-operator-*` extensions kept) runs on this document and on the committed one before they are compared. Two CI gates, both blocking: the generated TypeScript client is byte-identical, and oasdiff reports no difference between the two documents. To prove in the first slice: that the 3.1 option and zod's output together need no hand-written fix per schema.
11. **An operation not built yet is left out of the comparison.** A route that is a dated gap (ADR-0125) is absent from this backend's document. Before both document gates, the operations listed in `backend-nest/conformance-gaps.toml` are removed from the committed document too, so both sides are compared on what this backend offers. The backend does not write schemas for routes it has not built.

**Parity notes** (details in the spec's parity table).

- **Validation errors.** For one invalid body, Pydantic and zod can report different codes or a different number of errors. The contract no longer asks for the same list in every case (`contract/behavior-cases.md`):
  - A body with a *shape error* (wrong JSON type, missing required field, unknown field, malformed JSON) answers `422` (`400` for malformed JSON) with at least one entry in `errors`. The suite sends one fault at a time. Matching Pydantic's full list is not required.
  - A well-shaped body that breaks *constraints* (length, range, format) lists all violated constraints; `errors` is compared as a set.
  - zod reports every issue of both kinds, so nothing is cut. The work that remains is the mapping table from zod issues to the contract's codes, and one rule: where zod reports several issues for one field and one constraint, the mapping keeps one.
- **Body fingerprint for idempotency.** Each backend hashes the raw bytes it received, so no cross-language canonical form is needed: a key is replayed against the backend that stored it. The same holds for cursor content and `ETag` values: opaque, private to a backend.
- **Numbers.** `JSON.parse` turns every number into a double. Fields that may exceed 2^53 and all decimals are strings in the contract (ADR-0063), so nothing is lost; a test sends a large integer where a string is expected and gets `422`.

**Depends on:** ADR-0006, ADR-0016, ADR-0025, ADR-0029, ADR-0060, ADR-0061, ADR-0062, ADR-0063, ADR-0064, ADR-0067, ADR-0068, ADR-0083, ADR-0089, ADR-0120, ADR-0125, ADR-0151, ADR-0159, ADR-0190.

## Sources

- [NestJS, validation (schema option, `StandardSchemaValidationPipe`, serializer interceptor)](https://docs.nestjs.com/techniques/validation)
- [NestJS, OpenAPI introduction](https://docs.nestjs.com/openapi/introduction)
- [Zod](https://zod.dev/) and [its JSON Schema output](https://zod.dev/json-schema)
- [Standard Schema](https://standardschema.dev/)
- [class-transformer repository](https://github.com/typestack/class-transformer)
- [nestjs-zod](https://github.com/BenLorantfy/nestjs-zod)
- [RFC 7396, JSON Merge Patch](https://rfc-editor.org/rfc/rfc7396)
- [RFC 9457, Problem Details](https://www.rfc-editor.org/rfc/rfc9457)

## Consolidation notes

- References to ADR-0150 now point to the shared record ADR-0120, which holds the rules common to every backend; this record keeps what is specific to Nest.js (R20).
- Rule 10 added: the document is OpenAPI 3.1, normalized, and the gate is the identical generated client, with oasdiff to explain (R2). Not verified here: the exact option of `@nestjs/swagger` 12 that selects 3.1 and its fit with zod's output; it is a check of the first slice.
- Rule 2 states the operation identifier form `<resource>_<action>` (R2).
- Rule 6 and the parity note follow the new rule on validation errors: at least one entry for a shape error, all for constraint violations, codes by constraint. Matching Pydantic's full list for shape errors is no longer required (R8).
- Rule 9 covers the operator document `contract/openapi-operator.json` and its extensions (R14, R16).
- Rule 11 added: a declared gap is left out on both sides before the client comparison (R5 and the added ruling R28).
- Opaque values are private to a backend (R24).
- The choice (zod 4 on NestJS's `schema` option, `@nestjs/swagger`) is unchanged.
- final check: rule 10 names two blocking gates (identical client and no oasdiff difference) and what normalization removes; rule 11 leaves gaps out before both gates, R28, R29, R48.
