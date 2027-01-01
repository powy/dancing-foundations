# The production image: the API and the built frontend, without Node (ADR-0082). Build it from
# the repository root: `mise run build:image`, which is `docker build --file infra/Dockerfile .`.
#
# Every base is pinned by version and digest, so a build reads the same bases tomorrow; Renovate
# proposes the next ones (ADR-0038). The Python, uv, Node and pnpm versions are those of
# `backend/.python-version` and `mise.toml`: a test keeps them equal.
#
# The shipped stage is Alpine: ADR-0078 makes every finding of the image scan block, and the
# Debian image holds hundreds with no fix, which no dated exception list can carry.

# The frontend: Node and the frontend's dependencies exist in this stage only.
FROM node:24.24.0-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS frontend
# The package manager at the version `mise.toml` pins, the same as everywhere else (ADR-0035).
RUN npm install --global --ignore-scripts pnpm@12.29.0
WORKDIR /build
# A frozen install needs the manifest of every member of the workspace, and the sources of the
# ones the build uses only (ADR-0102, rule 9). The install is filtered to the web application and
# what it depends on (`...`).
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY frontend/package.json frontend/
COPY e2e/package.json e2e/
COPY conformance/package.json conformance/
COPY packages/api-client/package.json packages/api-client/
COPY packages/theme/package.json packages/theme/
RUN pnpm install --frozen-lockfile --filter "frontend..."
COPY packages/api-client/ packages/api-client/
COPY packages/theme/ packages/theme/
COPY frontend/ frontend/
WORKDIR /build/frontend
# The build checks the types, compiles the messages of the enabled languages and bundles.
# `ENABLED_LOCALES` is passed by `mise run build:image` when the environment sets it, as
# `build:web` reads it (ADR-0076).
ARG ENABLED_LOCALES
RUN pnpm run build

# The backend's environment, installed from the lockfile with no development dependency. The
# project is installed in place (editable), at the path it runs from: the application finds
# `alembic.ini` beside `src/`, as in the repository. So is the authentication package, a path
# dependency at `../packages/auth` (ADR-0046): the application finds its migrations from it.
FROM python:3.14.10-alpine@sha256:9585527f17c3a40b81ccc6ddaedf7c50752e761dab54968009f7a4b634d4cc67 AS backend
COPY --from=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY packages/auth/pyproject.toml /app/packages/auth/
COPY packages/auth/src /app/packages/auth/src
# The texts of the emails, shared by every backend (CTR-R23): the application reads them at run time.
COPY contract/emails /app/contract/emails
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY backend/src ./src
# The application's own code is compiled here, since the final image writes no bytecode.
RUN uv sync --locked --no-dev \
    && python -m compileall -q src migrations ../packages/auth/src

# The final image: the same Python base, the environment and the sources, the built pages. No
# Node, no uv, no pip, no compiler: nothing that builds (pip also carries libraries of its own
# that the scan reports). It runs as an account with no rights and no home, and writes nothing.
FROM python:3.14.10-alpine@sha256:9585527f17c3a40b81ccc6ddaedf7c50752e761dab54968009f7a4b634d4cc67
# The packages with a fix that Alpine publishes before the base image is built again: they are updated
# here instead of let through in `.trivyignore` (ADR-0100). Remove a package from the line once the
# pinned base has its fix. No version: Alpine keeps only the newest build of a package.
RUN apk upgrade --no-cache busybox busybox-binsh ssl_client sqlite-libs
RUN addgroup -S -g 10001 app \
    && adduser -S -D -H -u 10001 -G app -s /sbin/nologin app \
    && rm -rf /usr/local/lib/python3.*/site-packages/pip* /usr/local/bin/pip* /usr/local/bin/idle*
# The label is what the cleanup after a build selects on (`mise run build:image`): it removes
# this project's images that lost their name, never another image of the machine.
LABEL dancing.build="true"
COPY --from=backend /app/backend /app/backend
COPY --from=backend /app/packages/auth /app/packages/auth
COPY --from=backend /app/contract /app/contract
COPY --from=frontend /build/frontend/dist /app/frontend/dist
WORKDIR /app/backend
ENV PATH="/app/backend/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    APP_FRONTEND_DIRECTORY=/app/frontend/dist
USER 10001:10001
EXPOSE 8000
# Exec form: the application is process 1 and receives `SIGTERM` itself, which starts the
# ordered shutdown (ADR-0080, ADR-0087). The platform's own probes call `/readyz`; the image
# holds no `curl` to call it with, so it declares no `HEALTHCHECK`.
CMD ["python", "-m", "app.serve"]
