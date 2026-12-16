# ADR-0213: What a feature holds for an organization is deleted by a cleanup the application hands over

- **Status:** Proposed
- **Date:** 2026-12-16
- **Topic:** Authentication and organizations
- **Related:** completes ADR-0044 (composite references, no cascade) and ADR-0003 (levels); C03, C11

## Context

An owner deletes a team organization with all it holds (C11). The deletion lives in `platform/organizations/`, which deletes the memberships and the invitations in turn, never by a cascade of the database (ADR-0044). A feature's table (the first is `items`, C03) refers to the organization with a foreign key, so the organization cannot be deleted while a row of a feature remains. But a platform module uses only the levels below it (ADR-0003): it cannot import a feature to delete its rows.

## Options

| Option | Pros | Cons |
| --- | --- | --- |
| **A cleanup per feature, handed over at assembly (chosen).** `delete_organization` takes a sequence of `async (session, organization_id)` functions and runs them first, in the same transaction; `main.py`, which may know every level, puts each feature's in `app.state.organization_cleanups` | Respects the levels; explicit, no hidden registry; a test sees the list; same transaction, so a refused deletion leaves every item | Each new feature adds one line in `main.py`, and forgetting it makes the deletion fail on the foreign key (a loud error, never silent data loss) |
| A `workflows/` function that deletes the features' rows, then calls the platform's | Fits the rule for cross-feature flows | The route is in `platform/`, which cannot call a workflow; the route would move up a level |
| A database cascade (`ON DELETE CASCADE`) | Nothing to remember | Refused by ADR-0044: deletion is the application's step, audited and visible in code |
| A registry the features fill at import | No line in `main.py` | Hidden global state, order depends on imports, hard to test |

## Decision

- `delete_organization(session, organization_id, cleanups)` (no default, so a new caller cannot leave them out) runs each cleanup before it deletes its own tables, on the caller's session; a cleanup deletes only what its feature holds for that organization.
- The application's assembly (`create_app`) sets `app.state.organization_cleanups`; the deletion route reads it.
- A feature that adds a table owned by an organization adds its cleanup to that list in the same change, and states the table's deletion in the retention registry (ADR-0079).

## Consequences

- A feature's table never blocks the deletion of an organization, and a refused deletion rolls the cleanups back with the rest.
- The personal organization's deletion with its account will pass the same list when it is built.
- Known limit: the cleanups run in the request's transaction while the organization's row is locked, so an organization with a very large number of rows holds its memberships still for that time. A batched deletion behind a "deleting" state is the follow-up when one feature needs it.
- The `items` cleanup is the first one: `features/items/service.py`, `delete_items_of_organization`.

**Depends on:** ADR-0003, ADR-0044, ADR-0079.
