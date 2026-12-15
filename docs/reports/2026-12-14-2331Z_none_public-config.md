# feat(backend): add GET /api/config with the frontend's flags and the enabled languages

- **Task ID:** 2026-12-14-2331Z_none_public-config
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 22 of 24 on build/services-and-roles, base feat/api-errors
- **Feature flag:** none

## Context
The API now answers `GET /api/config`, the public address from which the frontend learns its configuration (ADR-0082). The answer holds the release flags marked `frontend` with their state (ADR-0089) and the enabled languages (ADR-0076), and nothing else. It is built from an explicit typed model, `PublicConfig`, filled by one function from the flags' declarations and the settings, so a value added to the settings later never reaches the answer by accident. The route is born after the error format, as SHELL-Q12 asks. The settings gain `enabled_locales`, read from `ENABLED_LOCALES`, the same variable the frontend build already reads, so both sides name the same languages. The generated client is regenerated.

## Decisions made during the work
- To confirm: the languages are read from `ENABLED_LOCALES` without the `APP_` prefix of the other settings, because ADR-0076 names that variable and the frontend build and the image already use it; one value then serves both sides. The alternative was an `APP_ENABLED_LOCALES` duplicate that could drift from the build's.
- To confirm: the list is comma-separated, English by default, and the application refuses to start on an empty list, an empty piece, a duplicate or something that is not a code like `en` or `fr-CA`. The development pseudo-locale `en-XA` is a frontend build matter and is not listed by the API.
- To confirm: the answer is `{"flags": {name: bool}, "enabled_languages": ["en"]}`; the field names are mine, since no record fixes them. A flag not marked `frontend` is absent, even when on.
- To confirm: `Cache-Control: no-cache` on the answer (the browser keeps it and revalidates), since it changes with a deployment and not with a request. ADR-0082 names no rule for this address.
- To confirm: the route sits in `core/` (`public_config.py`) as infrastructure with no business table, next to the health checks.

## Open points
- No flag is declared yet, so `flags` is `{}` in practice; the mapping is tested with flags declared in the test.
- The frontend does not read the answer yet; that belongs to the frontend work that needs a flag or a second language.

## How to check
From a fresh checkout of the branch: `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test:web`. To see the answer: `ENABLED_LOCALES=en,fr mise run dev`, then `curl localhost:8000/api/config`.

## Verification
`mise run lint` and `typecheck` pass; `mise run test:unit` passes after two schema tests were updated to list the new path (285 passed, 2 failures fixed afterwards and rerun: 94 passed in those two files); `mise run test:web` 55 passed; `mise run generate:client` leaves the client current. New tests: `backend/tests/test_public_config.py` (14 cases). The database-backed suite (`mise run test`) was not run, as it needs the services. No red-test gate: the tests were written with the code and no spec requirement applies. A review by the review skill was not run in this session.
