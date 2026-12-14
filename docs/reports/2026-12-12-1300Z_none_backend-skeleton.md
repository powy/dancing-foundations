# feat(backend): add the application skeleton with typed settings and /healthz

- **Task ID:** 2026-12-12-1300Z_none_backend-skeleton
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 2 of 17 on build/services-and-roles, base build/services-and-roles
- **Feature flag:** none

## Context
The backend now exists as a Python project of its own, `backend/`, with a FastAPI application built from typed, immutable settings read from `APP_*` environment variables. With no variable set the process is a production one. The application answers `/healthz`, which checks nothing external, and importing it builds it and starts nothing, so its OpenAPI schema is produced with no database. A production application serves no documentation page. `core/` holds the clock helper `utc_now()` and the identifier helpers (UUIDv7, and UUIDv4 where a time must not be encoded).

The levels of ADR-0003 are Import Linter contracts: the order `workflows` → `features` → `platform` → `core`, no import between features, platform modules used through their `api.py` and not in a cycle, and `httpx` only in an adapter. Ruff refuses `os.environ`, `os.getenv`, `datetime.now`, `datetime.utcnow`, `date.today`, `time.time`, `uuid.uuid1` and `uuid.uuid4` outside their helper, and asks docstrings on the `api.py` of each platform module only. mypy is strict with the Pydantic plugin; pytest refuses a misspelled marker and turns warnings into errors. `lint`, `typecheck`, `test:unit`, the pre-push hook, the dependency scan and the CI plan cover the backend, and ADR-0096 records that one `ruff.toml` serves every Python project.

## Decisions made during the work
- To confirm: an adapter, for the `httpx` contract, is a module named `adapter` or a module inside a package of that name. ADR-0065 names no convention. Alternative: a folder named `adapters`. If wrong, the two `ignore_imports` expressions in `backend/pyproject.toml` and the test of the contract change together.
- To confirm: the settings default is the safest reading (`environment` is `production`), and `mise run dev:api` sets `APP_ENVIRONMENT=development`. Alternative: default to development, which is friendlier and unsafe when a variable is forgotten.
- To confirm: no module is exempt from the ban on `os.environ`, the settings module included, since pydantic-settings reads the environment itself. ADR-0047 says "outside the settings module"; the exemption can be added with the first need.
- To confirm: a production application serves no `/docs`, `/redoc` or `/openapi.json` (the reviewer of risks recommended it; the schema is still built by `app.openapi()`). No record decides this. Alternative: serve them everywhere, as FastAPI does by default.
- To confirm: bans of ADR-0047 are lifted at the line (`# noqa: TID251`) in the helpers and in the entry points of three repository checks, and for the whole folder in `scripts/tests/**`, because a per-file ignore of a rule also switches off the library bans (seen failing in a test). Recorded in ADR-0096, a new record that also states the one root `ruff.toml`.
- To confirm: the dev dependency `httpx` stays, as ADR-0030 names it, and Starlette's deprecation warning about its test client (which advises `httpx2`) is the only warning ignored. `httpx2` is a library no record has chosen.
- To confirm: `fastapi-cli` (for `fastapi dev`) is a development dependency, and `uvicorn` joins the runtime dependencies with the production entry point. `pytest-asyncio` and `pytest-xdist` of ADR-0030 wait for the first asynchronous test and the per-worker databases.
- To confirm: `test:unit` runs all backend tests, and `test` runs the same command after starting the test services, since no test needs a database yet. The first database slice must split them (a marker) and give the database tests a CI job.
- To confirm: the contracts for platform modules and adapters have nothing to match yet, so `unmatched_ignore_imports_alerting` is `none` for them, and `allowed_importers` of the `api.py` contract is empty until the slice that adds `app.db` lists it. The tests prove the contracts on fixture modules; the alerting should be set back to `error` with the first platform module and the first adapter.
- To confirm: the docstring rule asked on `api.py` is `D1` (a missing docstring), not the whole `D` family; the authentication package's public modules join the list when it is built.
- To confirm: dependencies were locked on 2026-12-12 at their latest versions, including `fastapi 0.168.0`, released the day before. Renovate's waiting period of 3 days (ADR-0038) does not apply to a first lock. Alternative: pin the previous release.
- To confirm: the exception of `S603` for `backend/tests/**` copies the folder-wide exception of `scripts/tests/**`, with a comment date that no check reads.

## Findings
- Ruff ignores a rule for a whole file, so an exception to one ban on `requests`-style libraries cannot be written as a per-file ignore without switching off the others. A test caught it.
- Import Linter's `protected` contract requires `allowed_importers` and refuses a module that does not exist, but accepts an empty list. `acyclic_siblings` needs `depth = 1` to look at platform modules only.
- A folder with no `__init__.py` is never part of the import graph, so a fixture module in it is never analyzed. The first version of the adapter case passed for that reason, whatever the ignore expression said.
- The decision check of ADR-0012 holds: `pydantic-core`, `psycopg[binary]`, `argon2-cffi` and `obstore` resolve to ready-made wheels for Python 3.14 on x86-64 Linux, arm64 Linux and arm64 macOS (`uv pip compile --only-binary :all:` for each platform). psycopg, argon2-cffi and obstore are not dependencies yet.

## Open points
- Only the `lint`, `typecheck` and `unit` jobs run the backend in CI, and nothing has been seen on GitHub.
- The expiry date written in `ruff.toml` comments is not checked by `exception_dates.py`, which reads the scanners' files only (already so for `scripts/tests/**`).
- Minor review findings left: `create_app` stores the settings on the application state with no reader yet; `new_random_identifier` has no caller (ADR-0084 requires the helper); the contract tests build their environment and parse Import Linter's text output in one function; the `test_settings` fixture shares a name with a test module; the CI plan chains two `startswith` calls.

## How to check
From a fresh checkout of the branch, with Docker only for the last two commands of the first block:
- `mise run setup`, then `mise run lint`, `mise run typecheck` and `mise run test:unit`.
- `mise run dev:api`, then `curl http://127.0.0.1:8000/healthz` answers `{"status":"ok"}`.
- `mise run scan:dependencies` (needs the network).
- To see a contract fail, add `import httpx` to a new `backend/src/app/core/example.py` and run `mise run lint`: Ruff and Import Linter refuse it; remove the file.

## Verification
- `mise run lint`: Ruff and format clean, the 5 contracts kept, zizmor without finding. `mise run typecheck`: mypy clean on 30 files of `scripts/` and 17 of `backend/`. `mise run test:unit`: 437 tests of `scripts/` and 35 of `backend/` pass. `mise run scan:dependencies`: no vulnerability, every license accepted.
- Seen failing on purpose: one fixture import per contract (feature to feature, `core` to `platform`, platform to feature, platform internals instead of `api.py` for a feature and for another platform module, a platform cycle, `httpx` outside an adapter, `httpx` imported by name, `httpx` in a module not named `adapter`), each breaking only its own contract; a misspelled marker; each Ruff ban and the missing docstrings on a platform `api.py`; mypy faults including `warn_unreachable` and the Pydantic plugin; removing the adapter expression from the configuration failed the allowed-adapter test. A real run of `mise run dev:api` answered `/healthz` with 200.
- Red-test gate: the tests were written with the code, and no separate arbiter verdict was taken for them; the review below covered them.
- Review: three reviewers (correctness, design, risk) in one round. One blocking finding, the adapter fixture that was never analyzed, was fixed and checked by removing the expression. Fixed minor findings: `fastapi-cli` out of production, no documentation page in production, helpers exempt at the line, `warn_unreachable` tested. The others are in "Open points" and "Decisions made during the work". No arbiter was run: the one blocking finding was reproduced by experiment.
