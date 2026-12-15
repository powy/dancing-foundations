# backend/AGENTS.md

Rules specific to the backend. The root [AGENTS.md](../AGENTS.md) comes first: its commands, its rules and the documents it points to apply here too. This file describes what exists; what is not built yet is in the decision records (`docs/adr/`).

## Commands

Run them from the repository root, through `mise` (ADR-0035).

| Command | Does |
| --- | --- |
| `mise run dev:api` | Run the API with reload (`fastapi dev`, which runs uvicorn, ADR-0087), with `APP_ENVIRONMENT=development` |
| `mise run serve:api` | Run the API from the production entry point (`python -m app.serve`), with the environment's `APP_*` settings |
| `mise run lint` | Ruff over every Python file, then the Import Linter contracts of `backend/` |
| `mise run typecheck` | mypy, strict, on `scripts/` and `backend/` |
| `mise run test:unit` | The tests of `scripts/` and of `backend/`: no database or service |
| `mise run test` | The backend tests, those marked `database` included, after starting the test services; one worker per core |
| `mise run migrate` | Apply every series of migrations to the development database, as the owner role (`alembic upgrade heads`) |
| `mise run db:revision -- -m "<message>"` | Generate a migration from the models, into the application's series |
| `mise run db:check` | Fail when the models and the migrated development database differ (`alembic check`) |
| `mise run lint:migrations` | Squawk on the SQL of the revisions added or modified since `BASE` (default `origin/main`) |
| `mise run test:main-on-new-schema` | The tests of `main` (`MAIN_CHECKOUT`) on the schema these revisions build |

## Structure

`src/app/`, in four levels that each use only the ones below (ADR-0003, `docs/architecture.md`): `workflows/` → `features/` → `platform/` → `core/`. `main.py` assembles the application and may know every level.

- `core/config.py`: the typed, immutable `Settings`, read from `APP_*` environment variables; `load_settings()` is the one place that reads them. Without a variable, a value takes its safest reading: `environment` is `production`. Add a setting as a typed field with that default, never as a read of `os.environ`.
- `core/clock.py`: `utc_now()`, the one read of the clock. Call it at the edge and pass the value down.
- `core/identifiers.py`: `new_identifier()` (UUIDv7) and `new_random_identifier()` (UUIDv4, where a time must not be encoded). Never `uuid.uuid4` elsewhere.
- `core/health.py`: `/healthz`, the liveness probe. It checks nothing external (ADR-0080).
- `core/database.py`: `Base` (the parent of every model, with the naming convention of constraints), `create_database_engine(settings)` (async, psycopg, explicit pool settings, UTC on every connection) and `create_session_factory(engine)` (`expire_on_commit=False`). Nothing connects at import. Pool settings are `APP_DATABASE_POOL_*`.
- `core/identity.py`: the `project_identity` model, the one-row table the start-up check reads (ADR-0080).
- `core/schema_check.py`: the comparison of revisions as pure functions over a list of `CodeSeries` (`compare_series`, `strictest`): behind beats ahead beats current. An unknown revision is attributed to a series with no revision of its own recorded. The worker and a second series reuse it as is.
- `core/startup.py`: `decide_start(series, state, expected_identity)` (pure; identity first, then the schema), `load_code_series()` (reads the migration files, no database), `read_database_state(engine)` and `run_startup_checks(engine)`, which the lifespan runs: a database that is behind, another project's or without identity raises `StartupRefusedError` and the process does not start; one that is ahead starts with a warning naming the unknown revision. `PROJECT_NAME` is the name the first migration writes; a derived project changes both. The application role reads `alembic_version` and `project_identity`, granted by the first migration.
- `core/readiness.py`: `/readyz`, 200 when `SELECT 1` answers within `APP_READINESS_TIMEOUT_SECONDS` (1.5 s) and the `ShutdownFlag` in `app.state.shutdown_flag` is not set, 503 otherwise, with no detail. The shutdown sequence sets the flag (ADR-0080).
- `main.py`'s lifespan opens the engine, runs the start-up checks and disposes the engine. A test that does not need them uses `TestClient(app)` without `with`, which does not run the lifespan; one that does asks for a database (`tests/database/test_startup.py`).
- `serve.py`: the production entry point, `python -m app.serve` (ADR-0087). `DrainingServer` subclasses uvicorn's `Server` and replaces `handle_exit`, the handler uvicorn installs for `SIGINT` and `SIGTERM`: the first signal sets the `ShutdownFlag` (so `/readyz` fails and a stream that watches the flag closes), waits `APP_SHUTDOWN_DRAIN_SECONDS` (5 s), then lets uvicorn stop; requests in progress then have `APP_SHUTDOWN_TIMEOUT_SECONDS` (15 s), and the lifespan closes the pool. A second signal skips the wait. `Settings` refuses a drain plus a timeout that reaches `APP_PLATFORM_GRACE_PERIOD_SECONDS` (30 s: the platform's, to set equal in the host). One process per container: no `--workers`, no reload. A container's `CMD` is the exec form, so the signal reaches it. Address, port, trusted proxy addresses and keep-alive come from `APP_HOST`, `APP_PORT`, `APP_TRUSTED_PROXY_ADDRESSES` and `APP_KEEP_ALIVE_TIMEOUT_SECONDS`. A uvicorn upgrade is gated by `tests/database/test_shutdown.py` (a real process; the same test with uvicorn's own `Server` fails on purpose) and by `tests/test_serve.py`, which checks the method against the pinned version. Do not write a stream that ignores the flag: it holds the shutdown until the timeout.
- `core/logs.py`, `core/redaction.py`, `core/request_id.py`, `core/request_context.py`, `core/telemetry.py`: instrumentation (ADR-0050). Logs go through the standard `logging`; `configure_logging(level)` (run by `serve()` and the lifespan) writes JSON lines to standard error, each with `request_id`, and `trace_id` and `span_id` when a span is open. The redaction filter replaces the value of a sensitive key passed with `extra=` (add a key to `SENSITIVE_KEY_PARTS`), a password in a URL and `token=…` pairs in a message; an exception is written as its type and frames, never its message. Never log a request body, a submitted value, a query string or an address that holds an identifier or a token: the access line (`app.access`, from `RequestContextMiddleware`) holds the route template, and uvicorn's own access log is off under `app.serve` (`mise run dev:api` still prints it, query included: development only). `httpx` is held at WARNING, since it logs each call's full address. `RequestContextMiddleware` keeps a received `X-Request-ID` only when it is 8 to 64 letters, digits, `-` or `_`, else makes a UUIDv7, and returns it in the header. `start_telemetry(settings)`, called by the lifespan, installs the OpenTelemetry providers once per process; importing the application installs none. Without `OTEL_EXPORTER_OTLP_ENDPOINT` (or a signal's own endpoint) no exporter exists. The FastAPI span holds the route template as `http.route` and blank address and query attributes (`scrub_server_span`); a query is one span with its placeholders, never a bound value, and `MessageScrubber` (the provider's first processor) removes exception and error messages from every span: the type and the frames stay. A test reads spans with the `spans` fixture (an in-memory exporter on the process's provider). The standard `OTEL_*` variables (endpoint, headers, sampler, service name) are the configuration; `mise run services:observability` starts Grafana's all-in-one image, and `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318` points the API at it. A new adapter's calls are traced by instrumenting its client when the adapter is written (`httpx` is not instrumented yet: no adapter exists).
- `db/models.py`: imports every model, for the migrations; a new model is imported here. Only this module may import a platform module's models.
- `alembic.ini` and `migrations/`: the migrations (ADR-0011). `env.py` runs them as the owner role from `APP_MIGRATION_DATABASE_URL`, one transaction per revision (`transaction_per_migration`), each connection with `lock_timeout` 5 s and `statement_timeout` 60 s (ADR-0075), and reads the application role's name from `APP_DATABASE_APPLICATION_ROLE` for the grants. The application's series is `migrations/app/versions/`, labeled `app`; a second series adds its folder to `version_locations`. A revision grants what its tables need to the application role, never more (ADR-0081). Never call `alembic revision` directly: `mise run db:revision` names the series. Read the generated file: autogeneration misses renames and some constraints.
- `main.py`: `create_app(settings)` builds the application; `app` is built from the environment at import and starts nothing, so the OpenAPI schema is produced by importing it, with no database (ADR-0029).

## Migration checks in CI (ADR-0075)

Three checks read every pull request that touches `backend/migrations/` (the `migrations`, `compatibility` and `database` jobs):

- **Squawk** reads the SQL of each revision the change adds, written alone with `alembic upgrade <parent>:<revision> --sql` (`repo_checks.migration_lint`), so a table of an earlier revision is an existing table: an index without `CONCURRENTLY`, a constraint validated at once, a direct rename and the like are refused. The offline SQL sets the two timeouts first, as every online connection does (`migrations/env.py`). `.squawk.toml` holds the PostgreSQL version. A justified exception is written in the revision, on the first line of the statement it excuses: `op.execute("-- squawk-ignore require-concurrent-index-creation\nCREATE INDEX ...")`; never in `.squawk.toml`.
- **Upgrade, downgrade, upgrade** (`tests/database/test_migrations.py`, in `mise run test`): the schema read from the catalogs (columns, indexes, constraints, privileges, relations, types, functions, triggers) after downgrading to `base` equals the empty one, and after upgrading again equals the first. A revision whose downgrade does nothing or fails breaks it.
- **The tests of `main` on the new schema** (`mise run test:main-on-new-schema`): the revisions of the pull request replace those of a checkout of `main` (`repo_checks.schema_overlay`), whose own tests then run, except `tests/database/test_migrations.py`, which tests the revisions on disk. A revision that removes what the deployed code still uses fails here, not in production.

## Test databases

A test that needs a database carries the `database` marker and asks for `cloned_database`: its own database, migrated to every head, dropped afterwards (ADR-0031). `empty_database` is the same with the roles and no tables, for a test that runs the migrations. Both are cloned from a per-worker template (`tests/conftest.py`), itself cloned from a migrated template that the server keeps, named after a hash of every series of migrations and of `migrations/env.py`: a changed migration builds a new one, a second run reuses it. Never connect to the development database from a test.

- `tests/database_clones.py`: the clone and drop helper. It refuses a server that is the development one or keeps its data safe, and a name it does not give; it only drops a database it created (it writes a comment on each), ends the sessions left on a source before cloning it, never retries a clone, and serializes the clones of one source with an advisory lock. Never create or drop a database in a test by another route.
- A test never assumes the name of its database, nor a generated identifier.
- The run ends with a line giving the number and time of the clones. `tests/measure_clones.py` compares the two clone strategies.
- Older migrated templates stay on the server until it stops: the test server forgets them (ADR-0032).

## What the tools refuse

Each rule has a deliberate fault in a test, and the message of the failing tool says what to do instead.

- **Import Linter** (`[tool.importlinter]` in `pyproject.toml`; faults in `tests/test_import_contracts.py`): the levels above; a feature never imports another feature; outside a platform module only its `api.py` is imported; platform modules form no cycle; only an adapter imports `httpx`. An adapter is a module named `adapter`, or one inside a package of that name (ADR-0065).
- **Ruff** (`ruff.toml` at the root, ADR-0096; faults in `scripts/tests/test_lint_rules.py`): `os.environ`, `os.getenv`, `datetime.now`, `datetime.utcnow`, `date.today`, `time.time`, `uuid.uuid1` and `uuid.uuid4` outside their helper; `print`; docstrings on the `api.py` of every platform module.
- **mypy**: strict, with the Pydantic plugin (`tests/test_type_check_rules.py`).
- **pytest**: `--strict-markers` and `filterwarnings = error`. Markers are `req`, `real_commit` and `database` (the test needs the test server, which `mise run test` starts; the unit tests skip it); a spec requirement is covered by `@pytest.mark.req("RFD-R1")` (ADR-0030). A misspelled marker fails.

Dependencies are exact (`==`) in `pyproject.toml`; `uv.lock` is committed and the commands run with `--locked`. A new library goes through a decision record first (root rule 14).
