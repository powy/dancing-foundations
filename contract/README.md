# The contract

Everything a backend must respect, in files that belong to no backend (ADR-0120, spec [CTR](../docs/specs/CTR-backend-neutral-contract.md)). Nothing in this folder imports backend code, and no program lives here. Clients are generated from these files, never from a running backend.

| File | What it is | Written by |
| --- | --- | --- |
| `openapi.json` | The public API document: OpenAPI 3.1, keys sorted. Committed; `mise run generate:contract` writes it from the FastAPI application, and CI fails when it is stale. | CTR-S1 |
| `openapi-operator.json` | The operator API document of the backoffice, an application apart from the public one (ADR-0114): every path is under `/api/operator`. Same form, same command as `openapi.json`. | the BKO spec, grown by each of its slices |
| `releases/` | Reserved: the schemas of released application versions. Not written yet. | the MOB spec |
| `problem-codes.json` | The public error code registry (ADR-0083) as data, edited by hand: the source of every backend's constants. | CTR-S4 |
| `behavior-cases.md` | The rules a document cannot express, each with a `CONF-` or `CASE-` identifier. | CTR-S3, grown by every later slice |
| `stored-formats.md` | What is written in shared database columns, to the byte. | CTR-S8 |
| `auth-vectors.json` | Test vectors of the stored formats, made by the reference backend. | CTR-S8 |
| `schema.sql` | The normalized `pg_dump` of the database the reference backend's migrations build: statements sorted, no comment, owner or session setting, the objects private to the backend left out. Committed; `mise run generate:schema` writes it, and `mise run check:schema` (the `database` job) fails when it is stale. | CTR-S7 |
| `schema-exclusions/` | `<backend>.txt`: the database objects private to one backend, one name per line: the migration tool's bookkeeping and the job engine's objects, nothing else. | CTR-S7 |
| `settings.md` | Every environment variable a backend reads, and the keys of a JSON log line. | CTR-S2 |
| `commands.md` | The required command set and the executable name of the images. | CTR-S3, completed in CTR-S12 |
| `conformance.env` | The settings every backend honors under the conformance suite. | CTR-S5 |
| `emails/` | The `.po` catalogs of the emails and one description per email. | CTR-S6 |

A file marked as not written yet is a name kept for a later slice: `mise run lint` accepts these names and no other at the top of this folder.

The names `packages/api-client` and `packages/operator-api-client` are reserved for the generated clients of the two documents. The client of `openapi.json` is `packages/api-client`, a member of the pnpm workspace (ADR-0102).

## Operation identifiers

Every operation has an `operationId` of the form `<resource>_<action>`: lowercase letters, two or more parts joined by `_` (`items_list`, `auth_sign_in`, `config_get`). The resource is the noun the route is about and the action what it does to it. An identifier is set by hand on each route, never derived from a Python function name or a path: a route with none fails when the application starts (a route kept out of the document, such as the frontend's files, needs none). A third part is allowed (`account_session_revoke`). Two operations never share one. The identifier names the generated client's functions, so renaming one is a breaking change of every client.

## Component names

Every schema in `components` has an explicit contract name (`ItemResponse`). A name ends in neither `-Input` nor `-Output`, because a model is not used both as a request and as a response, and FastAPI's default validation components (`HTTPValidationError`, `ValidationError`) do not appear. Renaming a component is a breaking change of the generated client.

## Changing the API

Change the FastAPI code, then run `mise run generate:contract` and `mise run generate:client`, and commit both results with the change. `generate:contract` writes both documents; the client of the operator API is not generated yet.

## Comparing another backend's document

Another backend generates its own document, `backend-<name>/openapi.generated.json`, never committed. `mise run contract-compare -- <name>` brings it and `openapi.json` to one form, then requires an identical generated client and no `oasdiff` difference. The accepted differences are what `scripts/src/repo_checks/openapi_normalization.py` removes or rewrites: the spelling of a nullable field, the order of keys, of `required` fields and of `parameters`, free text (`title`, `summary`, `description`, examples) and extensions other than `x-operator-*`. Anything else fails, the order of an enumeration and the names of the components included. The operations the backend declares as not built yet are left out of both documents first ([docs/backends.md](../docs/backends.md), CTR-R36).

## Problem codes

`problem-codes.json` is the closed list of the codes an API answer can carry. `codes` holds the codes of a problem: for each, its `status`, its problem `type` (`/problems/` and the code with dashes), its English `title` and the JSON Schema of its `params`. `field_codes` holds the codes of one field in error (`errors[].code`), each with the schema of its `params`; they are defined by the constraint (`string_too_long`), never by a validation library's error type. A `params` schema is an object that allows no other property, whose properties are all required integers or numbers (no submitted value can travel in a parameter), with a `title` that names its model when it has any. The FastAPI backend's constants are generated from the file: change it, then run `mise run generate:problem-codes`; `mise run lint` fails when the two differ. Adding a code to the file is a change of the public API.

## Changing the schema

Write the migration, then run `mise run generate:schema` and commit `schema.sql` with it: its diff shows the effect of the migration. The task migrates a throwaway copy of the test database's empty database as the owner role, dumps it with the `pg_dump` of the server's own container (so with the pinned PostgreSQL), and normalizes the dump with `scripts/src/repo_checks/schema_snapshot.py`. A new object of the job engine or of the migration tool goes in `schema-exclusions/fastapi.txt`; the task fails when such an object is missing there, or when an entry names nothing. Every constraint and index is named by the convention of `docs/conventions.md`: another backend's migrations must produce the same names.

## Comparing another backend's schema

`mise run schema-compare -- <name>` runs that backend's own migrations on a throwaway database of the test server, dumps and normalizes it in the same way, leaves out the objects of `schema-exclusions/<name>.txt`, and requires `schema.sql`. It then undoes every migration, which must give back the empty schema, and applies them again. Names, rights and the order of a table's columns are compared; the order in which objects were created is not, nor are rights on the database itself, which no migration may change. The tables the backend declares as not built yet are left out of both schemas ([docs/backends.md](../docs/backends.md)). A new backend adds its entry to `BACKENDS` in `scripts/src/repo_checks/schema_comparison.py`: its exclusion file, its bookkeeping tables, a word found in every name of its job engine's objects, and the two commands of its migration tool. An engine whose objects have plain names in a PostgreSQL schema of its own needs exclusions that name the schema first: they do not exist yet. These commands never go through `mise`, which would point them at the development database.
