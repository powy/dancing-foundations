# ADR-0103: Layout with several applications: one top-level folder per application, shared code in `packages/`

- **Status:** Proposed
- **Date:** 2026-12-14
- **Priority:** P2 (a real choice, a clear recommendation; cheap now, costly once many records name the paths)
- **Topic:** Repository and project structure
- **Related:** spec decisions MOB-D3, BKO-D3. The mobile spec (MOB) and its records (ADR-0105 to ADR-0112, ADR-0130 to ADR-0138) are proposed separately and are not yet in the repository; this record also serves the backoffice and the shared API client

**What is decided.** Where the mobile application, the backoffice, the other backends and the shared TypeScript packages live in the tree, and how the mobile application is organized inside.

| Option | Pros | Cons |
| --- | --- | --- |
| **One top-level folder per application (`backend/`, `backend-nest/`, `backend-rust/`, `frontend/`, `mobile/`, `backoffice/`), shared code in `packages/` (chosen)** | Nothing moves: every record, instruction file, CI rule and path filter that says `backend/` or `frontend/` stays true; one more application is one more folder with its own `AGENTS.md`; `packages/` already exists for the authentication package; a derived project deletes the folders it does not use | The root grows to about thirteen folders in the foundation, `contract/` and `conformance/` included (a derived project keeps one backend, so fewer); `packages/` holds Python and TypeScript packages side by side; `frontend/` no longer means "the only frontend" |
| `apps/` and `packages/` (`apps/api`, `apps/web`, `apps/mobile`, `apps/backoffice`) | The layout most JavaScript monorepo examples and generators use (Turborepo, Nx, the Expo monorepo guide); a short root | Every existing path changes, in some ninety records, the instructions, the CI plan and the image build, for a tidier listing and no behavior; the convention comes from tools the project does not use (ADR-0102) |
| A `js/` subtree holding the workspace (`js/web`, `js/mobile`, `js/packages/…`), other languages at the root | The workspace root is a folder of its own; nothing JavaScript at the repository root | Splits the repository by language, when changes go by feature across languages; `frontend/` still moves |

**Justification.** A layout is worth changing when it makes a change local or a rule checkable. Here the rename would do neither: boundaries are checked by tools on import paths (dependency-cruiser, the workspace), not by the depth of a folder. Keeping the names keeps the existing records and instructions true. The `apps/` layout is the more common one in the JavaScript world and would be the choice for a repository started today with only TypeScript in it; this one holds Python, Rust and TypeScript, and already exists.

**The tree.**

```
.
├── backend/                 # FastAPI, unchanged
├── backend-nest/            # Nest.js alternative (its own spec)
├── backend-rust/            # Rust alternative (its own spec)
├── frontend/                # the web application; its generated client moves out (ADR-0104)
├── mobile/                  # the mobile application (ADR-0138)
│   ├── AGENTS.md            # React Native rules
│   ├── app.config.ts        # the only place native settings are declared
│   ├── eas.json             # build-service template (ADR-0110)
│   ├── package.json
│   ├── .dependency-cruiser.cjs
│   ├── assets/              # icon, adaptive icon, splash image (placeholders)
│   ├── messages/            # translation catalogs (ADR-0108)
│   ├── e2e/                 # end-to-end flows (ADR-0109)
│   └── src/
│       ├── app/             # file-based routes (ADR-0105); compose features
│       ├── features/        # auth/ profile/ … — no imports between features
│       ├── components/ui/   # shared components (ADR-0106)
│       └── lib/             # session storage, API client set-up, platform adapters
│                            #   (crash reporting, push, ads: one small interface each)
├── backoffice/              # the operators' web application; same inner layout as frontend/
├── packages/
│   ├── auth/                # Python, unchanged
│   ├── auth-nest/           # TypeScript: the Nest.js backend's authentication module
│   ├── api-client/          # TypeScript: generated from contract/openapi.json, never edited by hand
│   ├── operator-api-client/ # TypeScript: generated from contract/openapi-operator.json (backoffice only)
│   ├── shared/              # TypeScript: pure code used by more than one application
│   ├── messages/            # the translation catalog shared by every application (ADR-0108)
│   └── theme/               # one CSS theme file: colors, radius, spacing (ADR-0106)
├── contract/                # the contract files, owned by no backend (ADR-0120, ADR-0123)
├── conformance/             # the black-box conformance suite, TypeScript (ADR-0124)
├── e2e/                     # Playwright, web and backoffice
├── infra/  scripts/  docs/
├── pnpm-workspace.yaml      # members and the catalog (ADR-0102)
├── pnpm-lock.yaml
└── package.json             # private; pins the package manager, holds no dependency of an application
```

**Rules.**

1. **The same inner layout in every TypeScript application.** `routes` (named `app/` in `mobile/`, the name its router requires), `features/<name>/`, `components/ui/`, `lib/`; a feature never imports another feature (ADR-0003). dependency-cruiser checks it with the same two rules in each application.
2. **Applications never import each other.** `frontend/`, `mobile/` and `backoffice/` import only `packages/*`. A package never imports an application. Checked by dependency-cruiser, and by pnpm: an application is not a dependency of anything.
3. **A feature keeps its name across applications.** `features/profile/` in `frontend/` and in `mobile/` are the same feature of the product, so a search finds both; their shared rules live in `packages/shared/src/profile/`.
4. **One `AGENTS.md` per application**, with what differs there; the root file stays the map (ADR-0004).
5. **Platform services behind one small interface each, in `mobile/src/lib/`.** Crash reporting (ADR-0134), push notifications (ADR-0132), ads (ADR-0112) and secure storage (ADR-0107) are each reached through an interface of the application's own, so the library behind it is replaced in one file.
6. **Names.** The glossary gains *web application* (`frontend/`), *mobile application* (`mobile/`) and *backoffice* (`backoffice/`); "frontend" alone keeps meaning the web application in existing records.

**Discussion.**

- **Renaming `frontend/` to `web/`** would make the names parallel. It is the same cost as the `apps/` option for one folder, and is left as a question to the owner (MOB-Q3); the default is no rename.
- **`packages/` in several languages.** Each package has its own manifest, and the workspace lists its members by name (ADR-0102), so the Python package is simply not a member. A `packages/ts/` level was considered and adds a path segment to every import for no check.
- **`mobile/e2e/` beside the application, not in `e2e/`.** The mobile flows use another tool (ADR-0109) and run on an emulator; they share nothing with the Playwright project but the stack they test.
- **Several backends.** A derived project keeps one backend folder. Whether the kept one is renamed to `backend/` is for the backend specs to say; the mobile application does not care: it knows only the API's address. The layout rules shared by the backends (the `contract/` folder, the process interface, CI) are in ADR-0123. The Rust backend's authentication module is a crate `auth` inside its own Cargo workspace, not a folder of `packages/`.
- **`contract/` and `conformance/`.** `contract/` holds what every backend is judged by (`contract/openapi.json`, `contract/openapi-operator.json`, `contract/releases/`, the schema snapshot and the other files of ADR-0120); the clients are generated from its files. `conformance/` is code: the suite run against each backend (ADR-0124). Neither belongs to a backend or to an application.
- **A desktop application later** would be one more folder (`desktop/`) holding a thin native shell around the web application's build (ADR-0137); nothing in this layout has to change for it.

**Depends on:** ADR-0001, ADR-0003, ADR-0004, ADR-0090, ADR-0102, ADR-0104, ADR-0106, ADR-0108, ADR-0123, ADR-0137, ADR-0138.

## Sources

- [Expo, work with monorepos (the `apps/` and `packages/` convention, not required)](https://docs.expo.dev/guides/monorepos/)
- [pnpm workspaces](https://pnpm.io/workspaces)
