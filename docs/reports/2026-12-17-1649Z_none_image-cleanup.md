# build(infra): label the production image and remove the project's unnamed images after each build

- **Task ID:** 2026-12-17-1649Z_none_image-cleanup
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 70 of 83 on build/services-and-roles, base feat/file-transfers
- **Feature flag:** none

## Context
Every rebuild of the production image moves its name (`snacky-app:local`) to the new build and leaves the previous one on disk without a name; Docker never deletes it, so the images pile up on a developer's machine. The image now carries the label `snacky.build="true"` (Dockerfile) and `mise run build:image` also passes it at build time, then runs `docker image prune --force --filter label=snacky.build=true`, which removes only this project's unnamed images. The name stays fixed. The end-to-end and conformance suites already remove their containers, networks and volumes in a `finally`; tests now pin the label, the prune and the absence of broader deletion, and `AGENTS.md` carries a short rule for images built by hand.

## Decisions made during the work
- To confirm: the label is `snacky.build=true`, on the final stage only.
  - Intermediate stages are build cache, not images, under BuildKit; the final image is the only one that loses a name.
  - Alternative: `build.labels` in Compose, which does not apply because no Compose file builds an image.
- To confirm: the scan keeps scanning the image `build:image` made (it already does, by the same fixed name), so no second build was added.
- To confirm: unnamed images from before this change carry no label and are not removed.
  - Several exist on the machine where this was developed; the first build after this change leaves its predecessor in the same state, once.
  - Removing them would mean an unlabelled prune, which the item forbids.
- To confirm: the end-to-end teardown stays in the existing pytest fixture's `finally` (plus a `down` at the start for a killed run), rather than a `trap` in the mise task. It also covers an interrupt.

## How to check
- `mise run test:unit` for the new tests in `scripts/tests/test_image.py`.
- `mise run e2e` and `mise run scan:image`, twice; then `docker images --filter dangling=true --filter label=snacky.build=true` shows nothing, and `docker system df` shows no growth between the runs.
- `IMAGE=snacky-no-such-image:none uv run --locked --directory scripts pytest -m e2e -s -x`: the stack fails to start, and `docker ps -a --filter name=snacky-e2e` and `docker network ls --filter name=snacky-e2e` list nothing.

## Verification
- `mise run test:unit`: 182 passed. `mise run lint` and `mise run typecheck`: pass.
- Two runs of `mise run e2e` (3 passed each) and `mise run scan:image` (clean). Both runs exited 0.
- `docker images --filter dangling=true --filter label=snacky.build=true`: empty before, after run 1 and after run 2.
- `docker system df` (images total, size):
  - before: 22, 13.38GB
  - after run 1: 23, 13.59GB. The previous, unlabelled `snacky-app:local` lost its name once; that is the one-time case above.
  - after run 2: 23, 13.59GB. No growth.
  - Containers (6), volumes (1) and build cache (0) are unchanged throughout.
- Deliberate failure: the end-to-end fixture's stack could not start, and no container or network of the project was left.
- The red-test gate does not apply: the tests are configuration checks written with the change, and no approved test changed.
- No review loop was run: a configuration-only change of a few lines, with its own tests.
