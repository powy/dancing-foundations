# ADR-0101: The end-to-end stack: Caddy as the HTTPS proxy, Playwright in its container

- **Status:** Proposed
- **Date:** 2026-12-12
- **Topic:** Testing
- **Related:** completes ADR-0034 (Playwright against the full stack) and ADR-0082 (the production image behind a small HTTPS proxy); uses ADR-0043 (the queue) and ADR-0087 (trusted proxy addresses)

## Context

ADR-0082 says the end-to-end stack runs the production image in its production settings behind "a small HTTPS proxy", at the address `https://localhost`, and names no proxy. ADR-0034 asks for Playwright in TypeScript. Neither says how the browsers run: they need system libraries that some development machines cannot install, and ADR-0082 names browsers in Docker as its fallback.

## Decision

- **The proxy is Caddy, with its internal certificate authority (`tls internal`)**, in the stack of the end-to-end tests only (`infra/e2e/`). It creates its own certificate for `localhost` when it starts, so no script of ours runs and nothing is installed or trusted on a machine. It forwards `/` to the application and sets the forwarded address, protocol and host itself. The image is pinned by version and digest, which Renovate updates (ADR-0038).
- **The suite runs in Playwright's official container**, of the exact version of `@playwright/test` (a test keeps the two equal; the image is pinned by digest too), locally and in CI. `mise run e2e` installs the suite's packages from its lockfile, builds the production image, starts the stack, runs the container with `docker compose run`, and removes the stack whatever the result. Nothing is installed on the machine beyond the pinned tools.
- **The address stays `https://localhost`.** The suite's container shares the proxy's network namespace (`network_mode: service:proxy`), so `localhost` is the proxy itself, on its port 443, with no port published on the machine and no host name to declare. This keeps ADR-0082's test address, and its fallback of a host name inside Docker is not needed. ADR-0082 and ADR-0034 need no correction.
- **The certificate is accepted, not trusted.** The configuration sets `ignoreHTTPSErrors`, as ADR-0082 asks, because the proxy's authority is private and new at each start.
- **The application trusts forwarded information from the proxy's address only.** The proxy has a fixed address in a network of its own (`E2E_SUBNET`, `E2E_PROXY_ADDRESS`), outside the range from which Docker gives the other containers theirs (`E2E_DYNAMIC_RANGE`); the application's `APP_TRUSTED_PROXY_ADDRESSES` is that one address, not the loopback it trusts by default and never a wildcard (ADR-0087). A test reads the setting the application's code computes in the running container and the address of the running proxy. No route of the application depends on the scheme yet, so the behavior itself is first tested by the cookie test of ADR-0082.
- **The stack is the production one**: the image as `mise run build:image` made it, no `APP_ENVIRONMENT` (which means production), no release flag set (ADR-0089), the application connecting as its own database role, and a release step (`migrate`) that applies the image's own migrations as the owner role. The database is in memory and not durable, with the same roles as the others (ADR-0081). The worker joins it in the stage that builds it.
- **One smoke test, in Chromium**: the health page loads over HTTPS under the security headers, reports no violation of the policy, and shows the answers of the API. The three browsers join with the cookie test of ADR-0082, which is its first acceptance test.
- **The queue runs it, and nothing before.** A workflow of its own (`end-to-end.yml`) has the job `end-to-end`, which starts only on a draft pull request opened by the merge queue's account from this repository (the condition of the text check). `.mergify.yml` asks for the check in `merge_conditions` and not in `queue_conditions`, and the ruleset of `main` does not require it, since it cannot pass before the queue (ADR-0043, ADR-0093). The final check of `ci.yml` does not wait for it.

## Alternatives considered

- **nginx.** The best-known proxy, but a certificate for `localhost` needs one made and given to it by a script of ours, which is code to keep and a certificate to renew.
- **Traefik.** Makes a default certificate for itself, which a browser refuses by name; a proper one needs a dynamic configuration file and its certificate resolver, more moving parts than a proxy this size needs.
- **A host name instead of `localhost`** (`https://app.test`). Needs an entry in the hosts file of each machine, with administrator rights; sharing the network namespace gives the real `localhost` for free.
- **Publishing the proxy's port on the machine and running the browsers on it.** Needs the system libraries of the browsers, which an immutable development system cannot install, and a free port 443.
- **The browsers inside the stack's network under a host name.** Would change the address; kept as the fallback ADR-0082 names, unused.

## Consequences

Two stacks cannot run on one machine under the same subnet: a second copy sets `E2E_PROJECT_NAME`, `E2E_SUBNET`, `E2E_DYNAMIC_RANGE` and `E2E_PROXY_ADDRESS` in its `.env`. The first run pulls two images (about 2 GB for Playwright's). Caddy's private authority is created at each start and the stack is removed after each run, so no certificate outlives a run. An advisory published against the Playwright or Caddy image does not block a pull request, since no job of a pull request scans them: they exist in the test stack only, and the merge queue is where they run.
Until the first email, the stack has no mail catcher and no worker; each joins with the first test that needs it. So does an identity provider (`infra/e2e/oidc.yml`): the mock one, with a second process of the image that signs in through it. That process alone runs as `development`, since production refuses a provider over `http`.

**Depends on:** ADR-0034, ADR-0043, ADR-0082, ADR-0087, ADR-0089, ADR-0100.
