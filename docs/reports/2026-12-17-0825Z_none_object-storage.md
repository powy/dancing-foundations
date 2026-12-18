# feat(backend): add the S3 file storage implementation and its emulator

- **Task ID:** 2026-12-17-0825Z_none_object-storage
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 68 of 77 on build/services-and-roles, base feat/storage-interface
- **Feature flag:** none

## Context
File storage gets its second implementation (ADR-0056, ADR-0057). `S3FileStorage` in `core/storage/s3.py` speaks the S3 protocol through obstore, with explicit timeouts and bounded retries, and runs the same contract suite as the local implementation. A write is one atomic put, so a failed stream leaves nothing at the key; a ranged read is cut to the object first, since the protocol refuses an empty or out-of-range range. The contract runs against SeaweedFS in a `storage` Compose profile that only `mise run services:storage` starts, with the bucket created at start and one disposable identity in `infra/seaweedfs/s3.json`. `mise run test:storage` runs the tests marked `storage_s3`, which the everyday `mise run test` leaves out. A `storage` job of the pull request checks runs them when the backend, the Compose file or the emulator's configuration change. Not built here: the settings that choose an implementation, the transfer routes, and the real-bucket `storage check` command.

## Decisions made during the work
- To confirm: SeaweedFS 4.58 is the emulator, as ADR-0057 chooses, in a `storage` profile so the everyday run starts no extra container. Alternative: S3Proxy, the record's fallback. Logged as a decision.
- To confirm: the emulator is not added to the end-to-end stack, although the item mentions it: nothing selects a storage implementation until the settings and the transfers exist, so the container would be unused. Logged as an assumption.
- To confirm: obstore is pinned to 0.12.1 (exact, as the project pins) with 3 retries within 30 seconds, a 5 second connect timeout, a 15 minute request timeout (body included) and path-style addressing. Alternative: boto3 in a thread, the record's fallback. Logged as a decision.
- To confirm: the S3 tests run one after another on one bucket, emptied before and after each, instead of one bucket per worker, since a real provider cannot create buckets on the fly.
- To confirm: a signed URL living more than 7 days is refused with `ValueError` in the S3 implementation, since SigV4 refuses it; the interface and the local implementation do not cap it.
- To confirm: the class is named `S3FileStorage` and takes an obstore `S3Store`, not `ObjectFileStorage` as ADR-0055 says, so that its settings (path style, SigV4) are explicit; GCS or Azure would add a sibling class over the same contract.
- To confirm: the CI job runs on pull requests only; ADR-0057 also names the merge queue, which today runs the end-to-end workflow alone.
- To confirm: `read_range` makes a `HEAD` before the `GET` to cut the range to the object; the alternative is to catch the server's refusal of a range past the end, which differs between providers.
- Correction (2026-12-18): `test:main-on-new-schema` leaves out the S3 contract tests (`tests/test_storage_s3.py`), as `mise run test` does: once they are on the base, the compatibility job, which starts no S3 emulator, failed on all of them. They are left out by their file, not by their marker: the base of this branch does not know the marker `storage_s3`, and pytest refuses an unknown marker in `-m`.

## Findings
- obstore raises the built-in `FileNotFoundError` for a missing object, not only its own `NotFoundError`, so the implementation catches that.
- The full contract (32 checks) passed on SeaweedFS at the first complete run, including a write in progress being invisible and a failed multipart write leaving nothing.

## Open points
- A read is one request, so an object a client takes more than 15 minutes to receive is cut; reading in bounded ranges pinned to the first version's ETag would remove the limit, and belongs with the transfer routes.
- obstore's `put` with a stream may leave unfinished multipart parts when the stream fails; none showed in the emulator's upload folder after the test, but the test cannot see them on a real provider. Production buckets should carry an abort-incomplete-multipart lifecycle rule.
- No concurrency limit, error translation or spans yet around obstore calls (ADR-0065): they come with the settings and the transfer routes.
- The checks guard the portable core only; behavior of a real provider is for `storage check` (storage-consistency item).
- Two uncommon S3 differences are untested: a key that is also a prefix of another key is allowed by S3 and refused by the local implementation, and the last-modified instant of a write comes from a `HEAD` after the put.

## How to check
From a fresh checkout of the branch with Docker running: `mise run setup`, then `mise run test:storage` (starts the emulator and runs the 35 S3 tests), `mise run lint`, `mise run typecheck`, `mise run test:unit`, `mise run test` and `mise run test:services`.

## Verification
- `mise run lint` and `mise run typecheck`: clean.
- `mise run test:storage`: 35 passed (the 32 contract checks plus the faulty-implementation, large-object, signed-URL and multipart-failure tests).
- `mise run test`: 1071 passed. `mise run test:services`: 16 passed. Scripts tests: 723 passed.
- `mise run test:unit`: the git-hook tests hit a transient `bus error` of the secret scanner once; rerun, all 18 pass.
- Red-test gate: the contract suite approved for the previous item is reused unchanged; the new tests add two faulty S3 implementations the contract must reject, so no separate arbiter pass was made.
- Review (one round, correctness and design reviewers; the risk reviewer was not needed: no auth, database, permission or public API change): one blocking finding, the 60 second whole-request timeout cutting long reads, accepted by both reviewers and fixed by raising it to 15 minutes, with the remaining limit written under Open points. Fixed too: the write closes its source stream on failure, the 7 day signed URL cap, the narrower compose-task test, the backend `AGENTS.md` entry. Not acted on: moving the validation shared with the local implementation into helpers, reading the write instant from the put's ETag, ranged reads pinned by ETag, the two S3-specific fault tests duplicating local ones (kept, they run on the real server), and ADR-0065 concurrency and error translation (deferred, above).
- After the fixes: `mise run test:storage` 35 passed, lint, mypy and import contracts clean, `scripts` services tests 12 passed.
