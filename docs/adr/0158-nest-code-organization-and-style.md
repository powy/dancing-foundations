# ADR-0158: Code organization and style in the Nest.js backend: the three levels as folders, Nest modules as wiring, rules as pure functions

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Repository and project structure
- **Related:** spec decision NEST-D9. Applies ADR-0003 (code organization), ADR-0047 (code style) and ADR-0091 (error policy) to a framework built on classes, decorators and dependency injection

**What is decided.** NestJS organizes code in *modules* (a class that declares controllers and *providers*, the objects its dependency injection container builds) and encourages class-based services. The foundation organizes code in three levels checked by a tool (ADR-0003), writes business rules as pure functions (ADR-0047) and returns business outcomes as union types (ADR-0091). This record decides how the two fit, so the Nest.js backend reads like the FastAPI one and not like a second architecture.

**Where code lives.**

| Option | Pros | Cons |
| --- | --- | --- |
| **The three levels as folders, one Nest module per feature or capability, boundaries checked by dependency-cruiser (chosen)** | Same tree, same rule and same words as the FastAPI backend (`core/` → `platform/` → `features/` → `workflows/`), so a person or an agent moves between backends without relearning; dependency-cruiser is already the TypeScript boundary tool of the repository (ADR-0003, ADR-0103), with the same two rules; Nest modules stay what the framework needs them for, the wiring | A Nest module's `exports` list and the folder's `api.ts` say the same thing twice; one more configuration file |
| Nest's usual layout: one folder per module at one level, any module importing any other through Nest `imports` | What the Nest documentation and most tutorials show; nothing to configure | Nest checks which providers a module may inject, not which files import which: a plain TypeScript `import` of another module's internal file compiles; features come to depend on each other, which ADR-0003 set out to prevent |
| A workspace of libraries (Nx `libs/`, or one pnpm package per feature) with `@nx/enforce-module-boundaries` or eslint-plugin-boundaries | Boundaries by package; the usual answer in large Nest codebases | Nx is not adopted (ADR-0102); a package per feature is heavy for a foundation; needs ESLint, which the repository does not use (ADR-0027) |
| Ports and adapters everywhere, with `@nestjs/cqrs` (commands, queries, handlers, event bus) | Well known in enterprise Nest teams | The layers and the event bus ADR-0003 and ADR-0072 declined ("no plugin system or event bus"); many files per endpoint, which agents reproduce unevenly |

**Justification.** The decision the base took is about locality of change and enforced boundaries; none of its reasons depends on Python. Nest's module system gives injection scoping, not import boundaries, so the tool check is still needed, and the repository already has the tool. Keeping the same tree also lets the proofs of each stage name the same places in every backend.

**The tree.**

```
backend-nest/
  package.json  tsconfig.json  .dependency-cruiser.cjs  AGENTS.md
  migrations/                 application series: SQL files (ADR-0154)
  src/
    main.ts                   entry point of the public application (ADR-0152)
    backoffice.ts             entry point of the backoffice application (ADR-0114)
    worker.ts                 entry point of the worker (ADR-0157)
    cli.ts                    entry point of the operations command line (ADR-0074)
    app.module.ts             assembly of the public application: modules, filters, guards
    backoffice.module.ts      assembly of the backoffice application
    db/schema.ts              registry of every table definition (the assembly exception of ADR-0003)
    core/                     infrastructure, no business table: settings and flags, database pool,
                              unit of work, clock and identifiers, problem details, email transport,
                              FileStorage interface and implementations, logging, telemetry
    platform/                 shared capabilities, each used only through its api.ts:
                              organizations/ accounts/ audit/ files/ tasks/ operators/
    features/
      items/                  items.module.ts items.controller.ts items.service.ts
                              items.rules.ts items.schemas.ts items.tables.ts
    workflows/                orchestration spanning several features, when needed
  test/
    unit/  integration/
packages/
  auth-nest/                  the authentication package for Nest (ADR-0156)
```

**Rules.**

1. **Levels.** Each folder imports only the ones below it: `workflows` → `features` → `platform` → `core`. A business feature never imports another business feature. A platform capability is imported only through its `api.ts`. The entry points and the two assembly modules may import everything. dependency-cruiser checks these rules and forbids cycles, with the configuration of the web application adapted to four levels; the check is seen failing once (NEST-S0).
2. **Nest modules are wiring.** One module per feature and per platform capability. It lists its controllers and providers, and exports exactly the providers its `api.ts` re-exports; a test compares the two lists for each platform module. No module is `@Global()` except the ones of `core/` that every feature needs (settings, database, clock, logger).
3. **Controllers are the edge.** A controller parses the request with its schema (ADR-0155), calls one service function, and maps the result to a response or a problem (ADR-0083). It holds no rule.
4. **Services are classes with no state of their own.** Nest injects through class constructors, so a service is a class; its only fields are its injected dependencies (adapters, other services' public interfaces), all `readonly`. It performs I/O and calls rules. It receives what varies per request as arguments: the transaction, the `OrganizationContext`, the current time. No request-scoped provider (Nest's `Scope.REQUEST`): it rebuilds the dependency chain on every request and makes the request an ambient value.
5. **Rules are pure functions** in `<feature>.rules.ts`, over `readonly` data, with no import from `@nestjs/*`, the database or the clock. They are tested with plain unit tests, without the Nest testing module.
6. **Business outcomes are discriminated unions; failures are thrown** (ADR-0091, rule 8). An outcome is an object type with a `kind` (`{ kind: "refund_exceeds_payment"; max_amount_cents: number }`); a function returns a union of them; the caller handles it with a `switch` whose `default` branch calls `assertNever(result)`, so `tsc` fails when an outcome is added and not handled. No Result library (neverthrow, Effect). A service takes every decision before its first write (decide, then write).
7. **What Nest runs before the handler throws.** Guards (session, organization membership, permission, feature flag, minimum application version) cannot hand a value to the handler's return type, so they throw typed exceptions, as FastAPI dependencies raise (ADR-0091, rule 4). One global exception filter maps them, the outcomes turned into problems, and every unexpected error to RFC 9457 responses. Nest's built-in `HttpException` classes are not thrown by application code: their default body is not the contract's.
8. **The transaction is an argument, never ambient.** The unit-of-work helper of `core/` is the only way to obtain a transaction handle (ADR-0153). Decorators that open a transaction around a method and carry it in `AsyncLocalStorage` (`@Transactional()` of `@nestjs-cls/transactional` or `typeorm-transactional`) are not used: the transaction would be invisible in the code, and `enqueue` could no longer require it as a typed argument (ADR-0053).
9. **One way to do common things** (ADR-0047), with the TypeScript bans: the current time only from `utcNow()` of `core/` (`Date.now`, `new Date()` without argument and `Temporal.Now` banned elsewhere); identifiers only from the helper (ADR-0084); `process.env` only in the settings module; outgoing HTTP only in adapters (dependency-cruiser keeps the HTTP client there); logging only through the injected logger (`console` banned). The linter of ADR-0027 carries these bans.
10. **Decorators stay at the edge.** `@Controller`, `@Injectable`, `@Module`, route and parameter decorators are used as Nest documents them. No decorator of our own carries business behavior (a caching, retrying or transactional decorator hides an effect); a custom parameter decorator may only read what a guard attached to the request.

**Example.**

```ts
// items.rules.ts — pure
export type RenameOutcome =
  | { kind: "renamed"; title: string }
  | { kind: "title_unchanged" }
  | { kind: "item_archived" };

export function decideRename(item: Readonly<ItemRow>, title: string): RenameOutcome {
  if (item.archived_at !== null) return { kind: "item_archived" };
  if (item.title === title) return { kind: "title_unchanged" };
  return { kind: "renamed", title };
}

// items.controller.ts — the edge
const result = await this.items.rename(organization, itemId, body.title, version);
switch (result.kind) {
  case "renamed":
  case "title_unchanged":
    return toItemResponse(result.item);
  case "item_archived":
    throw problem("item_archived");
  case "version_conflict":
    throw problem("version_conflict");
  default:
    return assertNever(result);
}
```

**Discussion.**

- **Classes, without the object-oriented style ADR-0047 declined.** The class is the unit Nest injects, nothing more: no inheritance between services, no base controller, no mutable field. The functional core is unchanged; only the shell has a class around it.
- **Testing.** Pure rules need nothing. A service is built by hand in a test (`new ItemsService(fakeStorage)`), since its constructor is its list of dependencies; the Nest testing module is kept for integration tests that go through HTTP.
- **Why not CLS.** `AsyncLocalStorage` is how the logger and OpenTelemetry carry the request and trace identifiers (ADR-0050), which is context for diagnostics. A transaction or an organization is an input of the business code, and ADR-0054 asks for it as an explicit argument.
- **Operators.** `platform/operators/` owns the operator tables, the operator sign-in and the capabilities (ADR-0116, ADR-0117). It is a small module of its own, beside the authentication package and not inside it: it calls the package's primitives and pure second-factor functions (ADR-0156). Only the backoffice assembly mounts its routes; a test checks that the public assembly has no route under `/api/operator`.
- **Confidence.** As for ADR-0047: reasoned, to confirm on the first feature with a real rule (`can()`), with the same three questions.

**Depends on:** ADR-0003, ADR-0027, ADR-0045, ADR-0047, ADR-0053, ADR-0054, ADR-0083, ADR-0084, ADR-0089, ADR-0091, ADR-0102, ADR-0103, ADR-0151, ADR-0153, ADR-0155.

## Sources

- [NestJS, modules](https://docs.nestjs.com/modules)
- [NestJS, injection scopes (cost of request scope)](https://docs.nestjs.com/fundamentals/injection-scopes)
- [NestJS, request lifecycle (guards, pipes, filters order)](https://docs.nestjs.com/faq/request-lifecycle)
- [NestJS, exception filters](https://docs.nestjs.com/exception-filters)
- [dependency-cruiser, rules reference](https://github.com/sverweij/dependency-cruiser/blob/main/doc/rules-reference.md)
- [TypeScript handbook, exhaustiveness checking with `never`](https://www.typescriptlang.org/docs/handbook/2/narrowing.html#exhaustiveness-checking)
- [Gary Bernhardt, Functional core, imperative shell](https://www.destroyallsoftware.com/screencasts/catalog/functional-core-imperative-shell)

## Consolidation notes

- Discussion point "Operators" added: the operator identity is a separate module in `platform/operators/`, not a session audience in the authentication package (R14).
- Folder names checked against the consolidated list: `backend-nest/`, `packages/auth-nest/` (R21). No change.
- The command line entry point serves the required set of `contract/commands.md` (R10); the tree is unchanged.
- The decision itself is unchanged.
