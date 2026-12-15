# build(infra): build the production image and scan it with Trivy

- **Task ID:** 2026-12-12-1805Z_none_production-image
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 14 of 17 on build/services-and-roles, base feat/serve-frontend
- **Feature flag:** none

## Context
The repository now builds one production image that holds the API and the built frontend, without Node (ADR-0082), and scans it with Trivy in CI (ADR-0078). `infra/Dockerfile` has three stages: Node builds the frontend, a Python stage installs the locked backend dependencies with no development group, and the final stage copies the backend folder and `frontend/dist` and runs `python -m app.serve` in exec form, as an account with no rights, so the application is process 1 and receives `SIGTERM` itself (ADR-0080, ADR-0087). The image carries the migrations and `alembic.ini`, so a release step can run `alembic upgrade heads` from it. Every base is pinned by version and digest, and a test keeps the Python, Node, uv and pnpm versions equal to `.python-version` and `mise.toml`.

Three tasks are added: `build:image`, `test:image` (contents, process 1, readiness failing on `SIGTERM`, `docker stop` without a kill, and Trivy blocking a deliberately faulty image) and `scan:image`. Trivy is pinned in `mise.toml` and blocks on every severity, unfixed findings included; exceptions go in `.trivyignore` under a dated comment, which the existing exception-date check now reads. A new `image` job in `ci.yml` builds, checks and scans the image; it is in `ALL_JOBS`, planned for the paths that enter the image, and one of the jobs the final check depends on. ADR-0100 (proposed) records the choices the earlier records leave open, chiefly the Alpine base.

## Decisions made during the work
- To confirm: the final image is the Alpine variant of Python, not Debian `slim`. Why: Trivy on `python:3.14.10-slim` reports 248 findings, most with no fix, and ADR-0078 blocks every finding and refuses to hide an unfixed one, so a Debian base cannot pass without hundreds of dated exceptions; the Alpine base reports none. Alternatives: Debian with exceptions, a distroless or Chainguard image (moving tags, no pin by version), `--ignore-unfixed` (contradicts ADR-0078). Recorded in ADR-0100 (Proposed) and the agent-log. If wrong: change the two `FROM` lines and the account creation of the Dockerfile.
- To confirm: the package installer is removed from the final stage. Why: its vendored libraries (urllib3, msgpack, setuptools) were reported by Trivy with fixes available only in newer pip releases, and a runtime image needs no installer. A test checks it is absent.
- To confirm: Trivy exceptions are lines of `.trivyignore` under `# expires YYYY-MM-DD: <reason>`, the form of the secret scanner's ignore file, checked by `repo_checks.exception_dates`. Alternatives: `.trivyignore.yaml` with `expired_at` (needs a YAML reader in a package that has no runtime dependency), Trivy's own `exp:` suffix. No exception exists today, so the file is absent.
- To confirm: the image is installed in place (editable) at `/app/backend`, not as a wheel in `site-packages`. Why: the start-up check finds `alembic.ini` beside `src/`, two folders above `app/core`; a copied package would look in the wrong folder. The application's own code is compiled in the build stage, since the final image writes no bytecode.
- To confirm: the image declares no `HEALTHCHECK`. Why: it holds no HTTP client, and the platform's probes call `/readyz` (ADR-0080).
- To confirm: the `image` job runs `test:image` then `scan:image`, both on every change to `backend/` (tests apart), `frontend/`, the Dockerfile, its context file or the files the image tests share with the services tests. A change to the backend's tests alone does not build the image.
- To confirm: `ENABLED_LOCALES` reaches the build through a build argument, so `build:image` ships the languages `build:web` would.
- To confirm: the tests run the image on a throwaway database server of their own (Compose project name and free port), with the roles of `.env.example` pinned whatever a developer's `.env` holds, and migrate it with the image's own `alembic`.
- To confirm: no `trivy.yaml` may exist at the root (a test), since Trivy reads it by itself and it could soften the scan outside the dated exceptions; the scan reads only the local Docker image (`--image-src docker`).

## Open points
- A stop is checked on an idle container only. The application's defaults (5 seconds of draining, up to 15 seconds for requests in progress) fit a platform grace period of 30 seconds, not the 10 seconds `docker stop` allows by default; a deployment must set the grace period (stated in ADR-0100).
- Renovate will propose the Dockerfile's Node, Python, uv and pnpm versions apart from `mise.toml` and `.python-version`, and the version-equality test will fail until they are grouped; `pnpm@…` inside a `RUN` line is not seen by any Renovate manager. A rule in `renovate.json` (groups, and a regular-expression manager for pnpm) is left for a change of its own.
- The `arm64` build of the image was not tried. The `amd64` build installs every locked dependency from a `musllinux` wheel with no compiler.
- The test of Trivy on the faulty image passes the image name through `IMAGE`; a developer's `.env` that sets `IMAGE` takes precedence in mise and would make that test scan the production image instead.
- The image is neither signed nor pushed: that belongs to the deployment (ADR-0040). Rescanning the deployed digest is left to projects (ADR-0078).
- Trivy downloads its vulnerability database, so `scan:image` and part of `test:image` need the network, and a published advisory against the base blocks every pull request that builds the image, as ADR-0078 intends.

## How to check
From a fresh checkout of the branch, with Docker and the network:

- `mise install`, then `mise run build:image` (about four minutes the first time): the image `snacky-app:local` is built.
- `mise run test:image`: 7 tests pass (no Node, uv or pip in the image, account and exec form, process 1 and the security headers, readiness failing then a clean stop on `SIGTERM`, `docker stop` without a kill, Trivy refusing the faulty fixture, Trivy passing the production image).
- `mise run scan:image`: Trivy prints no finding and exits 0.
- `mise run test:unit`, `mise run lint`, `mise run typecheck`.

To verify on GitHub: the `image` job runs on a runner (Docker, `mise` installing Trivy through the aqua backend, the vulnerability database downloaded from the registry) and is counted by the `checks` job; a pull request with a deliberate fault (for instance a Dockerfile `FROM` an out-of-support Alpine) shows the job red and `checks` red. Not run here: no access to GitHub.

## Verification
- Faults seen failing and blocking, locally:
  - Trivy on the fixture image `alpine:3.10.9` (`test_trivy_blocks_an_image_with_a_known_vulnerability`): exit code non-zero with CVE identifiers in the output; the production image passes the same task. Before the Alpine base and the removal of pip, `mise run scan:image` failed on the production image with 248 operating-system findings and 8 Python findings.
  - The Dockerfile's `CMD` in shell form: `test_the_image_runs_as_an_account_with_no_rights_and_starts_in_exec_form` fails (`['/bin/sh', '-c', 'python -m app.serve']` instead of `['python', '-m', 'app.serve']`); with the exec form restored it passes. The process-1 and `SIGTERM` tests passed on the shell form because busybox `sh -c` executes its last command in place, which is why the exec form is checked on its own.
  - `image` removed from the `needs` of the `checks` job: `test_the_final_check_always_runs_and_depends_on_every_other_job` fails, naming `image`.
  - A missing exception date for `.trivyignore`: `test_the_command_reads_the_ignore_file_of_the_image_scanner` covers the refusal and the pass.
- `mise run test:image`: 7 passed. `mise run test:unit`: scripts 546 passed, backend 236 passed. `mise run lint`: passes (zizmor on the new job: no findings). `mise run typecheck`: passes.
- The red-test gate did not apply separately: the tests and the code were written together, and the faults above show each check failing.
- Review: one round, a risk reviewer and a correctness reviewer. No blocking finding. Fixed: the scan reads only the local Docker image; a `trivy.yaml` is refused; containers and the network no longer outlive a failed start in the tests; the image job is also planned for the services files and the files the image tests share; the application's code is compiled in the build; `ENABLED_LOCALES` reaches the build; the pip removal no longer names a minor version and is tested; the pinning, build-context and build-tool tests were made stricter (case-insensitive instructions, patterns checked against sample paths). Not fixed, listed above: Renovate grouping, the stop grace period of a deployment, the `.env` precedence in the faulty-image test.
