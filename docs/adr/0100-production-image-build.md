# ADR-0100: How the production image is built and scanned

- **Status:** Proposed
- **Date:** 2026-12-12
- **Topic:** Tooling, CI/CD and license
- **Related:** completes ADR-0082 (one image with the API) and ADR-0078 (Trivy on the image); uses ADR-0080 and ADR-0087 for the stop sequence

## Context

ADR-0082 says the image is a multi-stage build whose final stage holds Python and the built files, without Node. ADR-0078 says Trivy scans the image meant for deployment and that every finding blocks, whatever its severity, including a vulnerability with no fix. Neither names the base image, which decides whether that policy can hold: the Debian-based `python:slim` image reported 248 findings when this record was written, most with no fix available, and a dated exception for each is not a workable list.

## Decision

- **Three stages, from the repository root** (`infra/Dockerfile`, `mise run build:image`): Node builds the frontend; a Python stage installs the backend's locked dependencies with no development group; the final stage copies the backend folder and `frontend/dist` and nothing else. The build context is an allow-list (`.dockerignore` excludes everything, then names what the build reads), so no secret, dependency folder or history enters it.
- **The final stage is the Alpine variant of the pinned Python version**, with `pip` removed: the image holds no Node, `uv`, `pip` or compiler. Alpine's musl libraries needed no workaround: the build installs every locked dependency from a `musllinux` wheel, with no compiler (verified on `amd64`; the `arm64` build is not verified here). Each base image is pinned by version and digest, which Renovate updates (ADR-0038); a test keeps the versions equal to `.python-version` and `mise.toml`.
- **The backend stays where it runs.** The project is installed in place (editable) at `/app/backend`, because the start-up check finds `alembic.ini` beside `src/`; the image therefore also carries the migrations, and a release step can run `alembic upgrade heads` from the same image.
- **Process 1 is the application.** The command is in exec form (`python -m app.serve`), with no entry point script, so `SIGTERM` reaches the application and starts the ordered shutdown of ADR-0080. It runs as a numeric account with no rights and no home. The image declares no `HEALTHCHECK`: it holds no HTTP client, and the platform calls `/readyz`.
- **Trivy** (`mise run scan:image`, pinned in `mise.toml`) scans for vulnerabilities and secrets with `--exit-code 1` and every severity, never `--ignore-unfixed`. A finding in a package of the base image that Alpine has already fixed is corrected in the final stage, by updating that package by name (`apk upgrade`), until a rebuilt base brings the fix. An exception goes in `.trivyignore`, one identifier per line under a comment `# expires YYYY-MM-DD: <reason>`, checked by the same command as the other exception files.
- **CI has an `image` job**, planned for the paths that enter the image, which builds it, checks it on a real process (contents, process 1, readiness failing on `SIGTERM`, `docker stop` without a kill, Trivy blocking a deliberately faulty image) and scans it. It is one of the jobs the final check depends on.

## Alternatives considered

- **Debian `slim` as the final base.** The most common choice and the one with the fewest surprises for native wheels, but its unfixed findings make ADR-0078's blocking policy impossible without hundreds of exceptions.
- **A distroless or Chainguard image.** Fewer packages still, but the free versions of such images follow a moving tag, which does not fit a pin by version; the choice can be revisited by a record of its own.
- **Ignoring unfixed findings (`--ignore-unfixed`).** Contradicts ADR-0078, which states that having no fix does not hide a vulnerability.
- **A `HEALTHCHECK` in the image.** Needs a client in the image or a second process; the platform's probes do the same job.

## Consequences

An advisory published against the base image blocks every pull request that builds the image until the base is updated: this is the intended effect of ADR-0078. A dependency without a `musllinux` wheel would need a compiler in the build stage, never in the final one. The application's defaults (a draining delay of 5 seconds, then up to 15 seconds for requests in progress) fit a platform grace period of 30 seconds, not the 10 seconds `docker stop` allows by default: a deployment sets the grace period to at least 30 seconds, or a request still running after the delay is cut off (ADR-0080, point 5). The image is not signed or pushed anywhere yet: that belongs to the deployment (ADR-0040).

**Depends on:** ADR-0038, ADR-0078, ADR-0080, ADR-0082, ADR-0087.
