# ADR-0151: Node.js backend framework: NestJS

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decision NEST-D2. The TypeScript counterpart of ADR-0006 (FastAPI). The owner asked for a Nest.js backend; this record checks that choice against the real alternatives of December 2026

**What is decided.** Which framework the TypeScript backend of the foundation is built on. The backend is an alternative to the FastAPI one: same HTTP contract, same database schema, same guarantees (ADR-0125 says what "compatible" means). The framework must therefore carry everything the base decided: validation at the boundary, an OpenAPI document produced from the code, guards before the handler, one error format, an ordered start and stop, a worker and a command line sharing the services.

Figures below were read on 2026-12-14: versions and weekly downloads from the npm registry (week of 6 to 12 December 2026), usage from the Stack Overflow survey 2026.

| Option | Pros | Cons |
| --- | --- | --- |
| **NestJS 12 (chosen)** | The framework most asked for in TypeScript backend job offers after Express itself: 5.8 % of all developers use it (Express 15.6 %, Fastify 3.5 %), 26.5 million weekly downloads of `@nestjs/core`, 77,000 stars; a structure given by the framework (modules, controllers, guards, pipes, filters), so code written by different people or agents looks alike; version 12 (27 August 2026) ships as ESM, accepts a schema (Zod, Valibot, ArkType) directly on `@Body()`, `@Query()` and `@Param()`, and `@nestjs/swagger` 12 reads those schemas for the OpenAPI document; official packages for the pieces the base needs (OpenAPI, static files, testing module, standalone application for the worker and the command line); actively released (12.6.3 on 26 November 2026) | Classes, decorators and a dependency injection container, where the base prefers functions and explicit arguments (answered by ADR-0158); needs TypeScript's legacy decorators with emitted metadata, so it stays on TypeScript 6 and cannot use Node's native type stripping (ADR-0152); essentially one lead maintainer and a small core team, with a company (Trilon) around it; `@nestjs/swagger` writes OpenAPI 3.0 by default where FastAPI writes 3.1, so it is set to 3.1 (ADR-0120, ADR-0155) |
| Fastify 5, used alone | Fast; validation and serialization by JSON Schema are part of each route, and its OpenAPI plugin reads them; plugins with encapsulation; 25 million weekly downloads; governed under the OpenJS Foundation | No given structure: modules, injection, guards and their order are assembled by the project, which is what a foundation would then have to invent and document; fewer job offers name it; schemas are JSON Schema first, so sharing zod with the applications needs a bridge |
| Hono 5 | Small, fast, runs on every runtime; typed routes and a typed client; the fastest-growing (125 million weekly downloads, top satisfaction in State of JS 2025); `@hono/zod-openapi` | Its strengths are the edge runtimes and the typed client, which the foundation does not use (the client is generated from OpenAPI, ADR-0029); no structure given for a large application; version 5 is one week old (8 December 2026); few job offers ask for it yet |
| Elysia on Bun | Very fast; end-to-end types; a pleasant API | Tied to the Bun runtime, which ADR-0152 does not adopt; version 2 is a rewrite still in release candidate (2.0.0-rc.9, 10 December 2026); 2.3 million weekly downloads; production maturity could not be verified |
| AdonisJS 7 | The closest to Django or Laravel: authentication, ORM (Lucid), migrations, validation (VineJS), mailer and command line included and coherent; version 7 released 25 February 2026 | Its included parts replace what the base decided piece by piece (the authentication model of ADR-0017, the schema shared with the other backends, the job contract of ADR-0052), so most of them would be set aside; small job market; one main author |
| tRPC (or oRPC) | Types shared between server and client with no generation step | Not an HTTP contract: the mobile application, the backoffice and the other backends meet on OpenAPI. It answers a problem the foundation solved another way |
| Express 5, used alone | The most used and the most known (15.6 %); version 5 is stable and the npm default | No structure, no validation, no OpenAPI: everything is assembled by hand; it is what NestJS already uses underneath (ADR-0152) |

**Justification.**

- **Employability.** NestJS is the structured framework of the Node.js world, as Spring is for Java: job offers for a TypeScript backend name "Node.js" first and, when they name a framework beyond Express, most often NestJS. Fastify and Hono are admired and growing, but a project started on them needs people to learn that project's own structure.
- **A foundation needs a given structure.** The base compensates FastAPI's lack of structure with its own rules (ADR-0003) and tools. With Fastify, Hono or Express alone the same work is redone, plus the injection and the request pipeline. NestJS gives the pipeline (middleware, guards, interceptors, pipes, handler, filters) in a documented order, which maps one to one onto what the base calls dependencies, validation and exception handlers.
- **Dynamism.** Version 12 removed the two points on which NestJS looked dated: CommonJS only, and validation by `class-validator` with `class-transformer`, whose last release is from 2021. With schemas on the parameters (ADR-0155), the Nest.js backend validates with the same library as the web application's forms (ADR-0025).
- **Flexibility.** The HTTP layer is an adapter (Express, Fastify, and since 12.3 a `node:http` one), so the server underneath can change without touching controllers (ADR-0152). Business rules are pure functions and services receive their inputs explicitly (ADR-0158), so the part tied to NestJS is the edge and the wiring.

**Discussion.**

- **The honest weakness: governance.** NestJS depends on its author more than Fastify depends on any one person. The risk is of the same kind as Procrastinate's in ADR-0053 and is contained the same way: the code that matters (rules, queries, the authentication package's services) does not import the framework; what does is thin.
- **Performance is not a criterion here.** As in ADR-0087, the database and password hashing are the bottlenecks. The framework's overhead matters when a measurement says so, and the adapter can then change.
- **If the owner had not asked for NestJS.** Fastify alone would be the alternative to consider seriously: better governance, schemas at the heart, and the structure could come from the base's own rules as it does for FastAPI. It loses on employability and on the amount of structure to write and maintain in the foundation.
- **What NestJS does not bring.** No ORM, migrations, authentication or job queue of its own: each is decided in its record (ADR-0153 to ADR-0157), as for FastAPI.

**Depends on:** ADR-0003, ADR-0006, ADR-0029, ADR-0047, ADR-0120, ADR-0125, ADR-0152, ADR-0155, ADR-0158.

## Consolidation notes

- References to ADR-0150 now point to the shared records ADR-0120 (API contract) and ADR-0125 (what "compatible" means) (R20).
- The OpenAPI 3.0 point is settled: the backend sets `@nestjs/swagger` to 3.1 (R2).
- The decision itself is unchanged.

## Sources

- [NestJS 12 release](https://github.com/nestjs/nest/releases/tag/v12.0.0) and [announcement (Trilon, 28 August 2026)](https://trilon.io/blog/nestjs-12-is-now-available)
- [NestJS, migration guide (ESM, Node requirements)](https://docs.nestjs.com/migration-guide)
- [NestJS, validation (Standard Schema on parameters)](https://docs.nestjs.com/techniques/validation)
- [NestJS, first steps (HTTP platforms)](https://docs.nestjs.com/first-steps)
- [Stack Overflow Developer Survey 2026, technology](https://survey.stackoverflow.co/2026/technology/data)
- [State of JS 2025, back-end frameworks](https://2025.stateofjs.com/en-US/libraries/back-end-frameworks/)
- [npm download counts API](https://api.npmjs.org/downloads/point/last-week/@nestjs/core)
- [Fastify, long-term support](https://fastify.dev/docs/latest/Reference/LTS/)
- [Hono releases](https://github.com/honojs/hono/releases)
- [Elysia blog](https://elysiajs.com/blog)
- [AdonisJS blog](https://adonisjs.com/blog)
- [class-transformer repository (last release 2021)](https://github.com/typestack/class-transformer)
