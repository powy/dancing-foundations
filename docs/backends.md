# Backends

A project keeps one backend (ADR-0123). FastAPI is the reference: its code produces the files of [contract/](../contract/README.md). Another backend is proven equal on everything a client, an operator or a host can observe, except what it declares below as not built yet (ADR-0125). FastAPI is the only backend in the repository today.

## What each backend does not do yet

<!-- The parity table, written by `mise run generate:parity`: do not edit. -->

| Backend | Operations not built | Cases not kept | Tables missing | First end date |
| --- | --- | --- | --- | --- |
| `fastapi`, the reference | 0 | 0 | 0 | none |
| `rust` | 0 | 0 | 0 | none |

<!-- End of the parity table. -->

A backend with a gap past its end date is not offered to a new project.

## Declaring a gap

A backend beside the reference lists what it does not do yet in `backend-<name>/conformance-gaps.toml`, one entry per thing:

```toml
[[gaps]]
operation = "items_list"   # or: case = "CONF-ITEMS-001", or: table = "items"
reason = "The items come after the accounts."
expires = 2027-06-01
```

- **One name per entry:** an operation by its identifier in the API document, a case (`CONF-` or `CASE-`) of [behavior-cases.md](../contract/behavior-cases.md), or a table of [schema.sql](../contract/schema.sql).
- **`expires` is the first day the gap no longer holds** (UTC). From that day, the backend's checks fail until the gap is closed or its date is moved, which is a reviewed change.
- **After any change to the file,** run `mise run generate:parity` and commit this page. `mise run lint` fails when the page is stale, or when an entry is incomplete or names nothing of the contract. It does not fail on a date: a late backend never stops the reference's changes.

| Check of the backend | What a gap leaves out |
| --- | --- |
| `mise run contract-compare -- <name>` | A declared operation, in both API documents, with the components only it uses |
| `mise run schema-compare -- <name>` | A declared table, in both schemas, with its constraints, indexes, triggers and rights, the foreign keys of other tables that refer to it, the sequences it owns, and the functions that name it or that only its triggers run |
| `BACKEND=<name> mise run conformance` | The tests of a declared `CONF-` case, shown as skipped. A case that goes through every operation of the document is declared too while an operation is missing, and then proves nothing of the routes already built: `CONF-ORG-001`, which checks that a request with no session is refused, is one |
| `python -m repo_checks.behavior_cases coverage --backend <name> <junit.xml>…` | A declared `CASE-` case, which needs no passing test |

Anything else that differs fails, as before.

## What may differ for good

These differences are accepted and are not gaps. The list is closed (ADR-0125): a difference that is neither here nor declared above is a defect, and adding a line is a reviewed change.

| Item | Why it may differ |
| --- | --- |
| The job engine's objects and the migration tool's bookkeeping tables | They belong to each backend's tools; listed in `contract/schema-exclusions/<backend>.txt` (ADR-0121) |
| The content of a cursor or of an `ETag`, the fingerprint of an idempotent request, the rate-limit key | Clients treat them as opaque; only their behavior is contract |
| How many errors a `422` lists for a body with a shape error | At least one; every violated constraint for a well-shaped body (ADR-0120) |
| Free text: the `title` of a problem, log messages, descriptions in the API document | For developers only; clients compare `code` (ADR-0083) |
| The layout of emails | The texts are shared; the layout template is per backend (ADR-0123) |
| The operations command line beyond the required set of `contract/commands.md` | The operator API is the complete operations surface (ADR-0123) |
| Developer pages (`/docs`, `/redoc`), telemetry span names, the backoffice modules beyond the minimum | No client reads them; the manifest announces the modules (ADR-0191) |
| Performance, memory, start-up time, image size | Not part of the contract |
