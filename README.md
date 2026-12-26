# Dancing Foundations

A full-stack foundation for starting new projects: a FastAPI backend, a React frontend, PostgreSQL, and the tooling around them (pinned tools, git hooks, CI with a merge queue, security scans, a production image and an end-to-end suite). It holds no business feature yet: the application answers `/healthz` and `/readyz`, the frontend shows a health page, and every check has been seen failing on a deliberate fault.

## Quick start

**Windows: use WSL 2 only.** The project does not run on native Windows: the database driver's async mode fails there at the first query. Clone the repository inside a WSL 2 distribution (not under `C:\`) and run every command there; `mise run setup` refuses to start on native Windows (ADR-0088).

You need [mise](https://mise.jdx.dev) (version 2026.12.5 or later) and Docker with Compose. Nothing else is installed globally: mise installs the pinned tools, uv installs Python and the backend's packages, pnpm installs the Node projects' (one workspace).

```sh
mise run setup   # tools, dependencies, git hooks, local services, database migrations
mise run dev     # the API and the frontend, with hot reload
```

Then open:

- the frontend: <http://localhost:5173> (its `/health` page calls the API);
- the API: <http://localhost:8000/healthz> and <http://localhost:8000/readyz>;
- Mailpit, the development mailbox: <http://localhost:8025>.

Ports and names come from `.env`; copy `.env.example` to `.env` to change them. Ctrl-C stops the API and the frontend; the services keep running until `docker compose down`.

CI runs the same two commands on a fresh runner (the `clean-start` job).

## Commands you will use

| Command | Does |
| --- | --- |
| `mise run lint` and `mise run typecheck` | The linters and type checks, as CI runs them |
| `mise run test:unit` | Unit tests, with no database or service |
| `mise run test` | The backend tests, with the test database |
| `mise run test:web` | The frontend tests |
| `mise run e2e` | The end-to-end suite on the production image |

The full list, with what each command needs, is in [AGENTS.md](AGENTS.md).

## Where to read next

- How to work here: [AGENTS.md](AGENTS.md) (with [backend/AGENTS.md](backend/AGENTS.md) and [frontend/AGENTS.md](frontend/AGENTS.md)) and [CONTRIBUTING.md](CONTRIBUTING.md).
- What each backend does not do yet, and what may differ between backends: [docs/backends.md](docs/backends.md).
- Why each choice was made: [docs/adr/](docs/adr/README.md).
- Every document of `docs/`: [docs/README.md](docs/README.md). To start a project from this foundation: [docs/starting-a-project.md](docs/starting-a-project.md).
