# ADR-0115: Backoffice interface: a third application on the web application's stack, with a small resource layer of its own

- **Status:** Proposed
- **Date:** 2026-12-14
- **Topic:** Operations
- **Priority:** P1 (the layer every project's screens are written on)
- **Related:** spec decisions BKO-D3 and BKO-D12 to BKO-D17

**What is decided.** With what the backoffice's pages are built: the same stack as the web application or an administration framework, and which libraries a data-heavy tool adds. The owner's starting point, React and Vite, is kept by every option below; the question is what sits on top.

## The framework question

| Option | Pros | Cons |
| --- | --- | --- |
| **A separate application, `backoffice/`, on the web application's stack (Vite, React, TanStack Router and Query, react-hook-form and zod, Tailwind, shadcn/ui, Biome), plus a resource layer written in the project: about ten components and one `defineResource` function, on TanStack Table (chosen)** | Nothing new to learn or record: every frontend decision applies; the generated client's types reach the columns, the filters and the forms; the layer fits the API contract exactly (cursor pages, allow-listed sorts, named operations with a reason); the public bundle holds no operator screen; a project owns the layer and changes it, as it owns the shadcn components (ADR-0042) | The layer is written and maintained by the project: lists, filters, pages, export and the operation dialog, some 1,500 lines with their tests |
| shadcn-admin-kit (marmelab) on `ra-core`, the headless core of react-admin | Same visual base (shadcn/ui, Tailwind), same libraries underneath (TanStack Query, react-hook-form); MIT; lists, filters, forms, bulk actions and guessers ready; react-admin's concepts are known to many developers | A data-provider layer between the screens and the typed client: `getList("accounts", {pagination, sort, filter})` is addressed by a string and typed by hand, so the contract's types stop there; the provider assumes page numbers and a free `{field, order}` sort, where the contract gives cursors with no total (ADR-0060) and a closed list of orderings (ADR-0061): an adapter per resource, or a second API style for operators; with TanStack Router it runs through `ra-router-tanstack`, which gives up typed routes, typed search parameters, loaders and file-based routes (ADR-0023); named operations with reason, fresh proof and confirmation are custom code in any case; v2 has no stated stability level, 1.2k stars, and is installed by copying its code |
| react-admin itself (v5.15, MIT, about 27k stars, about 237k downloads a week) | The most used administration framework for React; mature; large documentation | The same data-provider mismatch; brings MUI and Emotion, a second component kit beside shadcn/ui; audit log, fine-grained permissions, editable tables and search are in the paid Enterprise Edition (from 145 euros a month) |
| Refine (`@refinedev/core` 5.0, MIT, about 36k stars, about 503k downloads a week) | Headless; an official shadcn/ui integration; access-control and audit hooks | No TanStack Router support (React Router, Next.js, Remix only); the company said in January 2026 that its main effort moved to its AI product, and the main branch had no commit for three months in December 2026; the same data-provider mismatch |
| An interface generated from the OpenAPI document (API Platform Admin's `OpenApiAdmin`, small generators) | No screen code at all | API Platform Admin's OpenAPI path is documented as "very basic", without pagination, and skips resources that do not follow its naming; the small projects have no release; a generated screen cannot know which operation needs a reason or a preview |
| Screens described by the server at run time (server-driven interface) | A backend adds a screen with no release of the backoffice | Three backends would each produce the same interface description: a second contract, larger than the API; Thoughtworks' Radar warns that such a protocol grows until it is hard to maintain |
| Pages of the web application, under a path | One application to build | Operator code ships from the public address; ruled out by the separate origin of ADR-0114 |
| Server-rendered pages from the backend | No second TypeScript application | Written three times, once per backend; a second way to build interfaces |

**Justification.** An administration framework pays back when the API has the shape the framework expects: free create, read, update and delete on resources, page numbers with a total, any sort. This API has another shape on purpose, each part accepted earlier for its own reason: cursors, closed lists of orderings and filters, and no generic write for operators (ADR-0113). Under a framework, either the operator API is bent to the framework, in three backends, or an adapter is written per resource and the types are lost on the way. What the frameworks give for free is then small, and what every screen needs (a typed call to a named operation, with a reason, a confirmation and a fresh proof) they do not have.

The project's own layer is small because the libraries underneath do the work: TanStack Table for the table, TanStack Query for the data and the cursor pages, TanStack Router for filters kept in the address, react-hook-form and zod for operation forms, the generated client for the types. The same building blocks are what shadcn-admin-kit assembles; here they are assembled for this contract. The reason not to take shadcn-admin-kit is its fit with the API contract, not its age: it has a release (v2.0.0, on Base UI, with TanStack Router through an adapter).

Two narrower alternatives were considered and set aside. Writing every screen by hand, with no shared layer: the resource layer is preferred for completeness and easy extension (ADR-0113). Page numbers (offset) for administration tables: lists use cursors everywhere, for one list contract across three backends, and no drift or slow deep pages (ADR-0190).

On the owner's criteria. Employability: React, Vite, TanStack and shadcn/ui are the popular choices of 2026 by themselves (State of React 2025: TanStack Query used by 68% of respondents, react-hook-form by 74%; TanStack Table has about 40 million downloads a week), and react-admin's ideas (resource, data provider, access control) are explained by the comparison above. Dynamism: nothing here is older than the web application's stack. Flexibility: the layer is the project's code, easy to change or to replace.

**The exit, written down.** If a project grows past what the layer handles well (some thirty resources, inline editing, tree or calendar views), shadcn-admin-kit is the path: same components and styling, its resources mounted beside the project's. It is to check again then: its stability statement, and whether the project's shadcn/ui primitives match (the kit moved to Base UI in v2; shadcn/ui's own default is Base UI since July 2026).

## The resource layer

Its parts live in `backoffice/src/lib/resource/` and `backoffice/src/components/resource/`.

| Part | What it does |
| --- | --- |
| `defineResource({...})` | One typed description per resource: its module and capabilities, the generated query options for the list and the detail, columns, filters (a zod schema of the address's search parameters), default sort, detail sections, operations, export |
| `ResourceListPage` | Table (TanStack Table, manual sort and pages), filter bar, search box, next and previous by cursor, column choice, row selection, bulk operation bar, export button, empty and error states |
| `ResourceDetailPage` | Header with identifier and status, sections of fields, related lists (each a small list of another resource), the operations available on this record (ADR-0191), the activity of the record |
| `OperationDialog` | The one way to run an operation: a form rendered from the operation's zod schema (generated), the target and the environment shown, the mandatory reason, the confirmation (typed for the dangerous ones), the preview where the operation has one, the fresh-proof prompt when the API asks, the `Idempotency-Key`, the result |
| `BulkOperationRunner` | Runs one operation over the selected rows, one call each, with progress, per-row result and stop (ADR-0190) |
| Field and filter renderers | A closed set by type: text, identifier (copy), instant (local time with the UTC value on hover), status badge, link to another resource, count, masked value; filters: text, choice, several choices, date range, identifier |
| Registries | Navigation, global search and command palette entries, built from the resource definitions and filtered by the manifest and the operator's capabilities (ADR-0191) |

Rules of the layer:

1. **Typed from the generated client.** A resource definition takes the generated query-option factories and types; a column on a field that does not exist is a type error. No string-addressed data provider.
2. **Filters, sort and cursor live in the address** (typed search parameters, ADR-0023 and ADR-0061), so every filtered list is a link that can be shared or bookmarked.
3. **A screen that does not fit is written by hand.** The layer is for the common case. The dashboard, the settings screen and the sign-in pages are plain routes. A resource may replace any part (a custom detail section, a custom cell).
4. **No abstraction before its second use** (ADR-0047): the layer is extracted in the slice that adds the second resource, from the code of the first.
5. **The generic part lives in this layer, not in the server.** The server keeps one list route and one detail route per resource (ADR-0113).

## Additions to the web application's stack

| Need | Choice | Priority | Why, and what was set aside |
| --- | --- | --- | --- |
| Tables | TanStack Table v9 (`@tanstack/react-table` 9.3, MIT), through shadcn/ui's Data Table pattern | P2 | Headless, the pattern shadcn/ui documents (its guide is on v9); sort and pages are done by the server (`manual` modes). Set aside: AG Grid (the full version is commercial), MUI X Data Grid (another kit) |
| Long lists | Nothing at first. TanStack Virtual (`@tanstack/react-virtual` 3.14, MIT) when a screen shows more than a page | P3 | Pages are bounded to 100 rows (ADR-0060), which needs no virtualization |
| Charts | None in the scaffold. shadcn/ui's Chart (Recharts 3.11, MIT) when a project adds a chart | P2 | The dashboard shows counts and states, and the API returns no time series; a chart library with nothing to draw is dead weight. The choice is recorded so a project does not open the question again |
| Command palette and global search | shadcn/ui's Command (`cmdk` 1.1.1, MIT) | P2 | Keyboard access to every screen and to the global search. To watch: `cmdk` has had no release since March 2025 and depends on Radix packages; the component is copied into the project, so it can be replaced by a Base UI combobox without touching its callers |
| Dates in filters | shadcn/ui's Calendar (`react-day-picker` 10, MIT) for date ranges; formatting by `Intl`, no date library (ADR-0047) | P3 | Compatibility of shadcn's Calendar with v10 to check when it is added |
| CSV export | Done by the server, streamed (ADR-0190); no CSV library in the browser | P2 | The server holds the allow-list of columns, the row limit, the audit record and the protection against formula injection. Set aside: building the file in the browser with papaparse, which would page through the whole list and escape the audit |
| Saved filters | The address is the filter. Named views are kept in the browser's storage, per operator | P3 | No table and no endpoint in three backends for a convenience. Shared views stored by the server are designed, not built |
| Operation forms | Rendered from the generated zod schema by a small renderer of the project (text, number, choice, switch, date, long text) | P2 | Set aside: react-jsonschema-form (`@rjsf/core` 6.11, Apache-2.0) and AutoForm: a second form system beside react-hook-form (ADR-0025) for forms of two or three fields |
| Environment marker | A permanent band with the environment's name and color, from `GET /api/operator/config` | P3 | ADR-0074 asks that the environment is shown before any risky action |

**Other rules.**

1. **Its own generated client.** The operator API has its own OpenAPI document, `contract/openapi-operator.json` (ADR-0190), so its own generated package, `packages/operator-api-client` (named after the API it is generated from), with its own freshness check. The public client (`packages/api-client`) never contains an operator route. The generated client is also one of the two blocking gates between backends: the one generated from a backend's document must be identical to the one generated from the committed file, and oasdiff must report no difference (ADR-0120). The generator, `@hey-api/openapi-ts`, looks stalled (no commit since 2026-09-30): it stays, its configuration isolated inside the two client packages, re-checked when the first package is created, with Orval as the candidate replacement.
2. **The same inner layout** and boundary rules as the web application (ADR-0103): `routes/`, `features/<module>/`, `components/ui/`, `components/resource/`, `lib/`.
3. **Translation** as everywhere (ADR-0076): texts in a catalog, English enabled, the French draft kept. The operator's language is the browser's, with a choice kept in the browser.
4. **Accessibility.** WCAG 2.2 level AA is the target, as for the web application: every action reachable by keyboard, tables with proper headers, dialogs that trap and return focus (the shadcn/ui primitives do), status never by color alone. An automated check (axe) runs on the main screens in the end-to-end tests.
5. **Tests.** Vitest and Testing Library with MSW handlers typed by the generated client (ADR-0033); Playwright journeys in the `e2e/` project against the backoffice's address (ADR-0034): in full on the reference backend in the merge queue, one smoke journey (one operator sign-in) on each other backend in the merge queue, the full run on each other backend nightly and not blocking (ADR-0123). The operator API itself is proven per backend by the conformance suite (ADR-0124), not by the interface's tests.

**Depends on:** ADR-0022 to ADR-0029, ADR-0033, ADR-0034, ADR-0042, ADR-0047, ADR-0060, ADR-0061, ADR-0074, ADR-0076, ADR-0103, ADR-0104, ADR-0113, ADR-0114, ADR-0120, ADR-0123, ADR-0124, ADR-0190, ADR-0191.

## Sources

Checked on 2026-12-14 (npm registry, GitHub and official documentation). GitHub release pages show day and month; the year 2026 is inferred for those.

- [react-admin releases](https://github.com/marmelab/react-admin/releases/latest) (5.15.8, 2026-12-07), [data provider list](https://marmelab.com/react-admin/DataProviderList.html) (no OpenAPI provider), [TanStack Router support and its limits](https://marmelab.com/react-admin/TanStackRouter.html), [permissions](https://marmelab.com/react-admin/Permissions.html), [Enterprise Edition](https://react-admin-ee.marmelab.com/)
- [ra-core, "UI kit agnostic"](https://marmelab.com/ra-core/getting-started/) (5.15.8; `react-router` is a peer dependency), [ra-core with TanStack Router](https://marmelab.com/ra-core/tanstackrouter/)
- [shadcn-admin-kit](https://github.com/marmelab/shadcn-admin-kit) (v2.0.0, 1.2k stars, MIT), [install by registry](https://marmelab.com/shadcn-admin-kit/docs/install/), [migration to Base UI](https://marmelab.com/shadcn-admin-kit/docs/migrate/). No stability statement found; compatibility with the Enterprise modules not verified
- [Refine, "Refine Core" announcement](https://refine.dev/blog/refine-core-introduction) (2026-01-12), [commits](https://github.com/refinedev/refine/commits/main/), [shadcn integration](https://refine.dev/docs/ui-integrations/shadcn/introduction/), [audit log provider](https://refine.dev/core/docs/audit-logs/audit-log-provider/)
- [API Platform Admin](https://github.com/api-platform/admin) (4.0.9), [its OpenAPI support, v3.1 documentation](https://api-platform.com/docs/v3.1/admin/openapi/), [api-doc-parser](https://github.com/api-platform/api-doc-parser)
- [TanStack Table, migrating to v9](https://tanstack.com/table/latest/docs/framework/react/guide/migrating) (9.3.1, 2026-10-12; `useTable`, the `features` option)
- [shadcn/ui Data Table](https://ui.shadcn.com/docs/components/data-table) ("This guide uses TanStack Table v9"), [Chart](https://ui.shadcn.com/docs/components/chart) (Recharts), [Command](https://ui.shadcn.com/docs/components/command) (cmdk), [Calendar](https://ui.shadcn.com/docs/components/calendar), [changelog: Base UI as the default](https://ui.shadcn.com/docs/changelog/2026-07-base-ui-default) (read through a search summary, not the page)
- [TanStack Router, search parameters validated by zod](https://tanstack.com/router/latest/docs/framework/react/guide/search-params)
- [OWASP, CSV injection](https://owasp.org/www-community/attacks/CSV_Injection)
- [Thoughtworks Technology Radar, server-driven UI](https://www.thoughtworks.com/radar/techniques/server-driven-ui)
- [The Register on State of React 2025](https://www.theregister.com/2026/02/17/react_survey_shows_tanstack_gains/) (press coverage of the survey; no figure found for TanStack Table, Recharts, react-admin or Refine)
- [react-jsonschema-form releases](https://github.com/rjsf-team/react-jsonschema-form/releases), [AutoForm](https://github.com/vantezzen/autoform)
