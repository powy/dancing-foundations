# ADR-0152: Runtime, HTTP adapter, module system and build of the Nest.js backend

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Backend
- **Related:** spec decisions NEST-D3 to NEST-D6. The TypeScript counterpart of ADR-0087 (application server) and of the Python tooling records (ADR-0012, ADR-0014). Priority P2: each choice has a clear recommendation and is cheap to change, but together they need the room of a record

**What is decided.** Four choices that NestJS leaves open: which runtime executes the backend, which HTTP server sits under NestJS (its *adapter*), which module system the code is written in, and how TypeScript is checked and compiled. Versions were read on 2026-12-14.

## Runtime

| Option | Pros | Cons |
| --- | --- | --- |
| **Node.js, the Active LTS line: 26 (chosen)** | The only runtime NestJS names as supported; LTS since 28 October 2026, maintained until April 2029; the `Temporal` API is on by default, which the API's microsecond instants need (ADR-0159); every library of this spec is tested on it first; one runtime for the backend, the web tooling and the mobile tooling, pinned once in `mise.toml` (ADR-0035) | Slower start and install than Bun; needs a compile step for TypeScript with decorators |
| Bun 1.4 | Fast install, start and tests; runs TypeScript directly | NestJS does not list it as a supported runtime (a native Bun platform was proposed and closed in October 2026); native modules and OpenTelemetry hooks are tested on Node first; a second runtime beside the Node the other applications need |
| Deno 2.9 | Permissions, built-in tooling | Same situation: not a supported NestJS runtime; every Deno request on the NestJS repository is closed |

**Rule.** The exact version is in `mise.toml` and in the `engines` field of `backend-nest/package.json`; a test of `scripts/` compares them with the base image of the Dockerfile, as ADR-0100 does for Python. A project moves to the next LTS line when it becomes Active, by a pull request.

## HTTP adapter

| Option | Pros | Cons |
| --- | --- | --- |
| **Express 5, through `@nestjs/platform-express` (chosen)** | NestJS's default: what `nest new` creates, what the documentation and most examples assume, 18.9 million weekly downloads against 3.4 million for the Fastify platform; Express 5 is the npm default, and version 4 ends in December 2027; the raw request stream, the raw body option and the middleware every guide names (helmet, static files) work as documented | The slowest of the three in NestJS's own benchmark; Express itself moves slowly |
| Fastify 5, through `@nestjs/platform-fastify` | About 40 % more requests per second than Express in NestJS's benchmark; `inject()` for tests without a socket | Official but second: guides and community modules are written for Express first, and some support it late (the community Better Auth module marks Fastify as beta); streaming an upload and reading the raw body need Fastify-specific parser configuration |
| The `node:http` adapter (`NodeAdapter`, recommended by the documentation since 12.3) | The fastest (about 50 % above Express); no framework underneath | A few months old and "not the default yet"; compatibility of the official modules with it could not be verified |

**Justification.** The same reasoning as ADR-0087, which kept uvicorn because it is FastAPI's default: the database and password hashing are the bottlenecks, and NestJS's documentation itself says the adapter "handles only a small part of each request". The default is what examples, agents and new contributors assume. Controllers do not import Express: the few places that touch the request and response objects (cookies, the upload stream, the raw body of webhooks, static files, the security headers) are in `core/` and in the authentication package's HTTP layer, so moving to the `node:http` adapter when it becomes the default changes those places only.

**Rules of the server** (ADR-0080 and ADR-0087 applied to Node).

1. **Three entry points, one image.** `node dist/main.js` (public application), `node dist/backoffice.js` (ADR-0114), `node dist/worker.js` (ADR-0157); the command line is `node dist/cli.js` (the required set of `contract/commands.md`, not the full catalog of ADR-0074). The image also carries a launcher with the executable name every image shares, the one fixed in `contract/commands.md` (CTR-S3, from the FastAPI image): it runs `node dist/cli.js` for the commands and the entry points above for the process commands, in exec form. Never `nest start`, `npm` or a shell in production: the process must receive `SIGTERM` itself (exec form, ADR-0080 point 6).
2. **One process per container.** No `cluster`, no PM2.
3. **The shutdown order is the application's own code.** NestJS's `enableShutdownHooks()` is not used: it closes the server as soon as the signal arrives. The entry point installs the `SIGTERM` and `SIGINT` handlers: readiness fails and open streams are told to close; the draining delay passes; `app.close()` stops accepting connections and waits for requests in progress, bounded by the graceful timeout, after which remaining connections are closed (`closeAllConnections()`); the database pool and the HTTP clients are closed; the process exits. In Node the application owns the `http.Server`, so nothing internal is overridden, unlike uvicorn (ADR-0087).
4. **Settings in code.** `trust proxy` set to the configured proxy addresses only, never `true` (ADR-0085 rule 6); the keep-alive timeout stated in one place with the proxy's; a body size limit per route kind (JSON small, uploads streamed and counted, ADR-0058).
5. **Guard.** The shutdown behavior is proven by the shutdown case of `conformance/process/` (ADR-0124; R50), not by a Nest.js-own test: it runs against the real process and the production entry point, and is the gate of every upgrade of NestJS, Express and Node.

## Module system and language settings

| Option | Pros | Cons |
| --- | --- | --- |
| **ESM, TypeScript 6.0 with strict settings (chosen)** | ESM is the default of NestJS 12 and of every other TypeScript project in the repository; libraries that are ESM-only (`file-type`, `cookie` 2, `openid-client` 6) import without workaround; TypeScript 6.0 is what `@nestjs/cli` 12 and `@nestjs/swagger` 12 declare | Relative imports carry the `.js` extension; OpenTelemetry needs a loader hook for ESM (spec, NEST-D31); TypeScript 6 while the npm `latest` is 7 |
| CommonJS | Auto-instrumentation and some older modules (`nest-commander`) are simpler | NestJS 12's packages are ESM, loaded through `require(esm)`; the direction the ecosystem is leaving |
| TypeScript 7 (the native compiler, npm `latest` since July 2026) | Much faster checks | NestJS's tools pin TypeScript 6; whether TypeScript 7 emits decorator metadata could not be verified; it shipped without the programmatic API that `@nestjs/swagger`'s plugin and typescript-eslint use |

**Rules.**

- `strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes` (an absent property and `undefined` are different, which the PATCH semantics of ADR-0062 rely on), `noImplicitOverride`, `noFallthroughCasesInSwitch`.
- `experimentalDecorators` and `emitDecoratorMetadata` are on: NestJS's constructor injection reads the emitted types. A class that is injected is imported as a value, never with `import type`; the linter's rule that rewrites such imports is off (spec, NEST-D36), and a test starts the application so a wrong import fails in CI.
- TypeScript's version for `backend-nest/` is its own entry in the pnpm catalog (`catalogs: nest`), because the catalog's shared `typescript` may move to 7 for the applications before NestJS supports it (ADR-0102 rule 2). ADR-0102 now records this need as the single allowed exception to its one-version rule, with `zod` 4 in the catalog and one allow-list for dependency build scripts; the workspace has one pinned pnpm version. To verify in the first workspace slice: that pnpm's strict catalog mode accepts named catalogs.

## Build and type check

| Option | Pros | Cons |
| --- | --- | --- |
| **SWC to compile, `tsc --noEmit` to check (chosen)** | SWC is NestJS's documented fast builder and emits decorator metadata; the same split as the web application (Vite compiles, `tsc` checks, ADR-0076); Vitest uses the same SWC settings through `unplugin-swc`, which NestJS's ESM starter preconfigures | SWC checks no types, so the `typecheck` task is mandatory in hooks and CI; SWC handles circular imports between decorated classes poorly, which ADR-0158's no-cycle rule already forbids |
| `tsc` for both | One tool | Slow rebuilds in development and in tests |
| Node's native type stripping, or `tsx`/esbuild | No build step | Type stripping rejects decorators; esbuild does not emit decorator metadata: neither can run a NestJS application |

**Discussion.**

- **`nest` CLI.** Used in development only (`nest start --watch` with the SWC builder, behind `mise run dev:api:nest`), never in production and never for generators that would write code outside the conventions of ADR-0158.
- **What would change this record.** NestJS making the `node:http` adapter the default; NestJS supporting TypeScript 7; Node 28 becoming the Active LTS (October 2027).

**Depends on:** ADR-0035, ADR-0080, ADR-0087, ADR-0100, ADR-0102, ADR-0114, ADR-0123, ADR-0151, ADR-0158, ADR-0159.

## Consolidation notes

- The TypeScript catalog entry is no longer an open point: ADR-0102 carries the Nest.js backend's needs; the named TypeScript catalog is the single allowed exception to its one-version rule, to verify against pnpm's strict catalog mode (R18 and the coordinator's alignment note).
- The command line is the required set of `contract/commands.md` (R10).
- Health addresses, shutdown order and log keys are the shared process interface of ADR-0123 (R10); the rules of this record implement it and are unchanged.
- The `backoffice.js` entry point serves the operator API of a separate operator identity (R14); nothing changes in this record.
- section H: rule 1 adds the launcher with the shared executable name of `contract/commands.md`, which runs `node dist/cli.js` and the entry points, H2; rule 5 names the shutdown case of `conformance/process/` as the proof, H3.

## Sources

- [Node.js release schedule](https://github.com/nodejs/Release) and [previous releases](https://nodejs.org/en/about/previous-releases)
- [Node.js 26.0.0 release notes (Temporal enabled by default)](https://nodejs.org/en/blog/release/v26.0.0)
- [Node.js, TypeScript support and its limits (decorators)](https://nodejs.org/api/typescript.html)
- [NestJS, first steps (platforms, Node requirements)](https://docs.nestjs.com/first-steps)
- [NestJS, performance (adapter benchmark)](https://docs.nestjs.com/techniques/performance)
- [NestJS, native Bun platform proposal (closed)](https://github.com/nestjs/nest/issues/18123)
- [NestJS, lifecycle events and shutdown hooks](https://docs.nestjs.com/fundamentals/lifecycle-events)
- [NestJS, keep-alive connections](https://docs.nestjs.com/faq/keep-alive-connections)
- [Node.js, `http.Server.close`, `closeIdleConnections`, `closeAllConnections`](https://nodejs.org/docs/latest-v24.x/api/http.html)
- [NestJS, SWC recipe](https://docs.nestjs.com/recipes/swc)
- [NestJS, migration guide (ESM)](https://docs.nestjs.com/migration-guide)
- [Announcing TypeScript 7.0](https://devblogs.microsoft.com/typescript/announcing-typescript-7-0/)
- [esbuild, TypeScript caveats (`emitDecoratorMetadata`)](https://esbuild.github.io/content-types/)
- [Express](https://expressjs.com/)
- [Node.js Docker best practices](https://github.com/nodejs/docker-node/blob/main/docs/BestPractices.md)
