# Dancing Foundations

A full-stack foundation for starting new projects: a FastAPI backend, a React frontend, PostgreSQL, and the tooling around them (pinned tools, git hooks, CI with a merge queue, security scans, a production image and an end-to-end suite). The application already has accounts, organizations with their members and invitations, files, an audit log with its Activity page, and one example entity, the items, to copy from.

## What it looks like

| Items | One item, with its attachments |
| --- | --- |
| ![The list of an organization's items, with the choice of their order](docs/screenshots/items.png) | ![The form that edits an item, above its attached file](docs/screenshots/item.png) |

| Members and invitations | Activity |
| --- | --- |
| ![The members of an organization with their roles, the invitation form and a waiting invitation](docs/screenshots/members.png) | ![The sensitive actions of an organization, the newest first](docs/screenshots/activity.png) |

`mise run screenshots` takes these pictures again from the current pages, with example data and one fixed date.

## Quick start

> **Windows: use WSL 2 only.** This project does not run on native Windows. Clone it inside a WSL 2 distribution (not under `C:\`) and run every command there. Why: the database driver's async mode (psycopg) cannot use the default event loop of native Windows and fails at the first query; the containers run in WSL 2 anyway; and CI tests Linux only, so a native Windows setup would break without anyone noticing. `mise run setup` refuses to start there. Details: [ADR-0088](docs/adr/0088-development-platforms.md).

### 1. Install what the project needs

Git, [mise](https://mise.jdx.dev/getting-started.html) 2026.12.5 or later, and a container engine with Docker Compose. Nothing else: mise and the setup install every other tool at its pinned version.

| System | How |
| --- | --- |
| Linux | Install [Docker Engine](https://docs.docker.com/engine/install/) with its Compose plugin, then [allow your user to run `docker`](https://docs.docker.com/engine/install/linux-postinstall/) without `sudo`. |
| Windows | In PowerShell as administrator, run [`wsl --install`](https://learn.microsoft.com/en-us/windows/wsl/install), restart, and open the distribution (Ubuntu by default). Inside it, follow the Linux line, and install Git and mise there too. Docker Desktop is not needed. |
| macOS | Expected to work, not tested. Any engine that provides the `docker` command will do. Docker Desktop is one, but it requires a paid subscription in companies with 250 or more employees or $10 million or more in annual revenue. |

Docker Engine is the only engine the project is tested with ([ADR-0086](docs/adr/0086-container-engine.md)). Whoever can run `docker`, person or coding agent, has root rights on the machine.

### 2. Start the application

Replace `REPOSITORY_URL` with the address of this repository. On Windows, run these in the WSL 2 distribution, from a folder of its own file system such as `~`; then open the project from your editor through its WSL support (in VS Code, the WSL extension, then `code .` in the folder).

```sh
git clone REPOSITORY_URL dancing-foundations
cd dancing-foundations
mise trust       # lets mise read this repository's mise.toml: look at it first
mise run setup   # tools, dependencies, git hooks, local services, database, demo data
mise run dev     # the API, the worker and the frontend; keep it running
```

### 3. Open it

Open <http://localhost:5173>. The pages first show accented, bracketed text (`[Çŕéáţé…]`): in development this is on purpose, so that a text written in the code instead of translated stands out ([ADR-0076](docs/adr/0076-translation.md)). To read them in English, run this in the browser's console, then reload:

```js
document.cookie = "PARAGLIDE_LOCALE=en; path=/; max-age=31536000";
```

Sign in with the demo account, `demo@example.org`, password `demo-passphrase-2026`. To create an account of your own, sign up with any address: every email the application sends arrives in Mailpit, the development mailbox: <http://localhost:8025>.

The API answers at <http://localhost:8000/healthz>.

### Stop it, or change a port

Ctrl-C stops the API, the worker and the frontend. The database and Mailpit keep running until `mise exec -- docker compose down`, which keeps the database but loses the emails in Mailpit.

If a port is already taken, copy `.env.example` to `.env`, change the port there, and run the command that failed again. A second copy of the project on the same machine needs its own ports and its own `COMPOSE_PROJECT_NAME`: without that name, both copies share one database.

## Commands you will use

| Command | Does |
| --- | --- |
| `mise run lint` and `mise run typecheck` | The linters and type checks, as CI runs them |
| `mise run test:unit` | Unit tests, with no database or service |
| `mise run test` | The backend tests; starts the test database |
| `mise run test:web` | The frontend tests |
| `mise run e2e` | The end-to-end suite on the production image |

The full list, with what each command needs, is in [AGENTS.md](AGENTS.md).

## Where to read next

- How to work here: [AGENTS.md](AGENTS.md) (with [backend/AGENTS.md](backend/AGENTS.md) and [frontend/AGENTS.md](frontend/AGENTS.md)) and [CONTRIBUTING.md](CONTRIBUTING.md).
- What each backend does not do yet, and what may differ between backends: [docs/backends.md](docs/backends.md).
- Why each choice was made: [docs/adr/](docs/adr/README.md).
- Every document of `docs/`: [docs/README.md](docs/README.md). To start a project from this foundation: [docs/starting-a-project.md](docs/starting-a-project.md).
