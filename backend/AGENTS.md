# backend/AGENTS.md

Rules specific to the backend. The root [AGENTS.md](../AGENTS.md) comes first: its commands, its rules and the documents it points to apply here too. This file describes what exists; what is not built yet is in the decision records (`docs/adr/`).

## Commands

Run them from the repository root, through `mise` (ADR-0035).

| Command | Does |
| --- | --- |
| `mise run dev:api` | Run the API with reload (`fastapi dev`, which runs uvicorn, ADR-0087), with `APP_ENVIRONMENT=development` |
| `mise run lint` | Ruff over every Python file, then the Import Linter contracts of `backend/` |
| `mise run typecheck` | mypy, strict, on `scripts/` and `backend/` |
| `mise run test:unit` | The tests of `scripts/` and of `backend/`: no database or service |
| `mise run test` | The backend tests, after starting the test services |

## Structure

`src/app/`, in four levels that each use only the ones below (ADR-0003, `docs/architecture.md`): `workflows/` → `features/` → `platform/` → `core/`. `main.py` assembles the application and may know every level.

- `core/config.py`: the typed, immutable `Settings`, read from `APP_*` environment variables; `load_settings()` is the one place that reads them. Without a variable, a value takes its safest reading: `environment` is `production`. Add a setting as a typed field with that default, never as a read of `os.environ`.
- `core/clock.py`: `utc_now()`, the one read of the clock. Call it at the edge and pass the value down.
- `core/identifiers.py`: `new_identifier()` (UUIDv7) and `new_random_identifier()` (UUIDv4, where a time must not be encoded). Never `uuid.uuid4` elsewhere.
- `core/health.py`: `/healthz`, the liveness probe. It checks nothing external (ADR-0080).
- `main.py`: `create_app(settings)` builds the application; `app` is built from the environment at import and starts nothing, so the OpenAPI schema is produced by importing it, with no database (ADR-0029).

## What the tools refuse

Each rule has a deliberate fault in a test, and the message of the failing tool says what to do instead.

- **Import Linter** (`[tool.importlinter]` in `pyproject.toml`; faults in `tests/test_import_contracts.py`): the levels above; a feature never imports another feature; outside a platform module only its `api.py` is imported; platform modules form no cycle; only an adapter imports `httpx`. An adapter is a module named `adapter`, or one inside a package of that name (ADR-0065).
- **Ruff** (`ruff.toml` at the root, ADR-0096; faults in `scripts/tests/test_lint_rules.py`): `os.environ`, `os.getenv`, `datetime.now`, `datetime.utcnow`, `date.today`, `time.time`, `uuid.uuid1` and `uuid.uuid4` outside their helper; `print`; docstrings on the `api.py` of every platform module.
- **mypy**: strict, with the Pydantic plugin (`tests/test_type_check_rules.py`).
- **pytest**: `--strict-markers` and `filterwarnings = error`. Markers are `req` and `real_commit`; a spec requirement is covered by `@pytest.mark.req("RFD-R1")` (ADR-0030). A misspelled marker fails.

Dependencies are exact (`==`) in `pyproject.toml`; `uv.lock` is committed and the commands run with `--locked`. A new library goes through a decision record first (root rule 14).
