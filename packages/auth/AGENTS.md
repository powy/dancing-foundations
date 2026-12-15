# AGENTS.md: packages/auth

The authentication package (ADR-0046, ADR-0072), a Python package of its own: its own `pyproject.toml`, `.python-version` and lockfile, installed by the backend as a path dependency (editable) until a second project uses it. Change it only for authentication work (root `AGENTS.md`).

- `src/foundation_auth/__init__.py`: what an application reads to run the package's migrations: `SERIES_LABEL` (`auth`), `MIGRATIONS_LOCATION` (an Alembic resource reference, `foundation_auth:migrations/versions`, resolved from the installed package) and `TABLE_NAMES` (the tables the package owns, which the application's autogeneration leaves out). A revision that creates a table adds its name to `TABLE_NAMES` in the same change.
- `src/foundation_auth/migrations/versions/`: the series, labeled `auth`, applied with the application's by `alembic upgrade heads`. A revision never reads the application's settings: the application role's name is `config.attributes["application_role"]` (ADR-0081). A published revision is never modified or removed (ADR-0011). The application's revisions that refer to these tables declare `depends_on` the package's revision.
- Create a revision of the package by hand or with `alembic revision --head auth@head --version-path packages/auth/src/foundation_auth/migrations/versions` run from `backend/`; `mise run db:revision` is the application's only.
- Checks: `mise run lint` (the root `ruff.toml`), `mise run typecheck` and `mise run test:unit` run the package's mypy and tests too.
