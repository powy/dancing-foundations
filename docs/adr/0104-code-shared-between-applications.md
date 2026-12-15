# ADR-0104: Code shared between applications: the generated client and pure TypeScript, never interface code

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P1 (it moves the generated client out of the web application and fixes the package boundaries)
- **Topic:** Repository and project structure
- **Related:** spec decision MOB-D4 (direction chosen by the owner on 2026-12-13: both applications kept, logic shared, interface separate). ADR-0130 holds the comparison with a universal application. The mobile spec (MOB) and its records (ADR-0105 to ADR-0112, ADR-0130 to ADR-0138) are proposed separately and are not yet in the repository; this record also serves the backoffice and the shared API client. When accepted, this record changes the place of the generated client named in ADR-0003, ADR-0029, ADR-0047 and AGENTS.md; those texts are corrected with the slice that moves it

**What is decided.** What the web application, the mobile application and the backoffice have in common in code, and in which form.

| Option | Pros | Cons |
| --- | --- | --- |
| **Share the generated client and pure TypeScript (schemas, rules, formatting, error codes, messages, theme tokens); each application writes its own interface (chosen)** | The contract with the API exists once, so a change breaks every consumer in the same pull request; rules are written and tested once; each interface uses its platform's own components, navigation and gestures; the web application keeps every frontend decision already taken | Screens are written twice (three times with the backoffice); a visual change is made in each application |
| One interface for web and mobile (a universal application) | One set of screens | Compared in ADR-0130: it reopens the accepted web stack and the tools are not mature enough to be a default |
| Share nothing: each application generates its own client and writes its own rules | No coupling at all; no workspace needed | The rules diverge silently (a password rule, a display rule for an error code); several generator configurations to keep equal |
| Share through published packages (a private registry) | Works across repositories | A release and a version per change; only needed with separate repositories (ADR-0102) |

**Justification.** What is expensive to keep consistent is the contract and the rules, and both are plain TypeScript with no interface in them. What is cheap to write twice, and better written twice, is the screen. The line is therefore drawn where the platform begins.

**The packages.**

| Package | Holds | Never holds |
| --- | --- | --- |
| `packages/api-client` (`@app/api-client`) | What the generator of ADR-0029 writes from the committed `contract/openapi.json` (ADR-0120), never from a running backend: types, call functions, TanStack Query option factories, zod schemas. Never edited by hand; its freshness check is the existing one, pointed here | The client's set-up: base address, credentials and error handling differ per application and live in each one's `lib/` |
| `packages/shared` (`@app/shared`) | Pure functions and constants, grouped by feature (`src/profile/`, `src/auth/`): form schemas beyond the generated ones, the mapping from an API error code to a message key (ADR-0083), the parsing of a problem-details body, display rules, the client-side mirror of permission rules (ADR-0045) | React, components, hooks, anything that touches the DOM, React Native, storage or the network |
| `packages/theme` (`@app/theme`) | One CSS theme file: colors, radius, spacing, fonts, light and dark (ADR-0106) | Code |
| `packages/messages` (`@app/messages`) | The translation catalog of the messages every application shows alike, the API error codes first (ADR-0108) | Messages of one application |

**Rules.**

1. **`packages/shared` is pure.** It imports neither `react`, nor `react-dom`, nor `react-native`, nor a browser global. Its `tsconfig` has no `DOM` library, so a browser API is a type error; dependency-cruiser refuses the three imports. Hooks stay in the applications.
2. **Second use.** A package is created, and code moves into it, when a second application needs it, in the pull request that adds the second use, never in anticipation (ADR-0047). `packages/api-client` exists from the first slice, since the mobile application is its second use; the others appear when their second use does.
3. **Source, not builds.** A package exports its TypeScript source, one entry per feature folder (`"exports": { "./*": "./src/*/index.ts" }`), so an application imports `@app/shared/profile` and there is no barrel of everything. Vite and Metro compile the source with the application; Metro resolves `exports` by default since React Native 0.79. No build step, no watcher, no stale output. Each package has its own `tsc --noEmit` and its own tests (Vitest, since it is plain TypeScript). A package is compiled the day something outside the repository consumes it.
4. **One exception to rule 3: `packages/messages`.** Message functions are generated from the catalog and not committed (ADR-0076); the tasks that compile an application's messages compile this package's first.
5. **The generated client stays committed** and checked by CI against `contract/openapi.json` (ADR-0029, ADR-0120), in its new place.
6. **Each package is a workspace member** with its own manifest (ADR-0102), `packages/theme` included.
7. **The client does not depend on which backend runs.** It is generated from the one committed document, `contract/openapi.json`; no application contains a branch on the backend's language. If two backends need different clients, the contract is broken and that is fixed in the backend: CI requires the client generated from each backend's own document to be identical to this one, and oasdiff to report no difference between the documents (ADR-0120).

**Discussion.**

- **What "interface separate" costs, honestly.** The default screens of a signed-in account exist twice. The foundation accepts it for the same reason it chose owned components over a kit (ADR-0042): the interface is where a product differs, and where sharing forces the lowest common denominator.
- **TanStack Query option factories** are generated in `packages/api-client` and import only types and `queryOptions` from the library, declared as a peer dependency; the query client itself is created in each application, so no React context crosses a package boundary.
- **Forms share their schema, not their fields.** A form's zod schema lives in `packages/shared` when both applications have the form; the fields are written per application (react-hook-form with its `Controller` on mobile, since React Native inputs are not DOM inputs).
- **The backoffice's client is a second package, not shared.** `packages/operator-api-client` is generated the same way from `contract/openapi-operator.json` and is imported by the backoffice only (ADR-0190). The web and mobile applications never import it: the operator API is not theirs to call.
- **The generator is a risk to know.** `@hey-api/openapi-ts` has had no release since June 2026 and no commit since 30 September 2026. Its configuration lives only in `packages/api-client` and `packages/operator-api-client`, so replacing it touches two packages; its activity is re-checked in the slice that creates the first package, with Orval as the candidate replacement. The checks below are done with that in mind.
- **To check in the first slices**, because a source package is compiled and type-checked by each consumer:
  - the generated client type-checks under the mobile application's configuration, which has no `DOM` library (`Request`, `Response`, `FormData`);
  - it runs on React Native's `fetch` unchanged, including `FormData` for file uploads (ADR-0058); not verified from documentation, which does not mention React Native;
  - Jest transforms workspace source (ADR-0109);
  - Expo's version check accepts dependencies written as catalog references (ADR-0102).

**Depends on:** ADR-0003, ADR-0029, ADR-0042, ADR-0045, ADR-0047, ADR-0058, ADR-0076, ADR-0083, ADR-0102, ADR-0103, ADR-0106, ADR-0108, ADR-0109, ADR-0120, ADR-0130.

## Sources

- [Turborepo, internal packages (source-only, compiled, publishable)](https://turborepo.dev/docs/core-concepts/internal-packages)
- [React Native 0.79: Metro resolves `exports` by default](https://reactnative.dev/blog/2025/04/08/react-native-0.79)
- [Expo, work with monorepos](https://docs.expo.dev/guides/monorepos/)
- [Hey API, fetch client](https://heyapi.dev/openapi-ts/clients/fetch)
- [React Hook Form, get started (React Native: `Controller`)](https://react-hook-form.com/get-started)
