# Architecture

The levels, who may use what, and the tools that check it. The reasons are in [ADR-0003](adr/0003-code-organization.md).

## Backend: `backend/src/app/`

Each level uses only the ones below it: `workflows/` → `features/` → `platform/` → `core/`.

| Folder | Holds | May use |
| --- | --- | --- |
| `workflows/` | Orchestration spanning several features | The levels below |
| `features/<name>/` | One business feature: `router.py`, `service.py`, `models.py`, `schemas.py` | `platform/` through its `api.py`, and `core/`; never another feature |
| `platform/<name>/` | Capabilities every feature needs: organizations, accounts, audit, files, tasks | Other platform modules through their `api.py`, without cycles; `core/` |
| `core/` | Infrastructure, no business table: configuration, database session, unit of work, email transport, storage interface, logging | Nothing above it |

- `main.py` assembles the application and may know every feature.
- `db/models.py` imports every model for migrations and relationships; only it and the migrations may import another module's models.
- Public operations return values or data objects, never ORM objects. The outer use case owns the transaction.
- `packages/auth/` is the authentication package, used through its public interface ([ADR-0046](adr/0046-authentication-module-packaging.md), [ADR-0072](adr/0072-authentication-package-boundary.md)).

Inside a feature, substantial business rules are pure functions and simple CRUD uses SQLAlchemy directly. An interface or a `repository.py` appears only for a concrete testing or integration need. External services are reached through one adapter each ([ADR-0065](adr/0065-calling-external-services.md)).

## Frontend: `frontend/src/`

| Folder | Holds | May use |
| --- | --- | --- |
| `routes/` | Pages, which compose features | Everything below |
| `features/<name>/` | One feature's components and hooks | `components/`, `lib/`; never another feature |
| `components/ui/` | Shared components | `lib/` |
| `lib/api/` | The generated client, never edited by hand | — |

## Enforcement

- Backend: Import Linter contracts, in CI and `mise run lint`.
- Frontend: dependency-cruiser (`frontend/.dependency-cruiser.cjs`), in CI and `mise run lint`.

## Reference module

`features/items/`, built in part (table, create, read, list, delete): copy its patterns.
