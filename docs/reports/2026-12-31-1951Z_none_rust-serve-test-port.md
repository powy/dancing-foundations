# test(backend-rust): keep the port of a program until it listens

- **Task ID:** 2026-12-31-1951Z_none_rust-serve-test-port
- **Spec / slice:** none
- **Ticket:** none
- **PR:** none yet · Stack: 1 of 87 on test/rust-serve-test-port, base main
- **Feature flag:** none

## Context
The tests that start the Rust program found a free port, released it, then gave its number to the program. Tests run in parallel, so another one could take the port in between; the test then ended on a refused connection, and the reason the program wrote was lost. This failed once in the merge queue, on the test of the exported traces and metrics, and took a pull request out of it.

A test now holds the port until the program answers on it, with a socket that is bound and never listens: the system gives that port to no other test. If something takes it all the same, the program is started again on another port, for that reason only and five times at most. When the program stops or never answers, the test shows its standard error. Only test code changes, with one rule in `backend-rust/AGENTS.md`; every existing test stays and keeps what it checks (RUST-R7, RUST-R25).

## Decisions made during the work
- To confirm: the port is held with a bound socket, and the restart on another port comes on top of it.
  The program cannot be given the port 0: `contract/settings.md` asks for at least 1, and no log says which port was obtained. A restart alone still releases a port before the program takes it, and leaves a moment where another program that answers `200` passes for the one started. Alternative: the restart alone, a few lines shorter.
- To confirm: the two tests of the exports send their request to `/readyz` instead of `/healthz`.
  Starting the program now calls `/healthz` first, and the exports of that request could have hidden a marker missed in the test's own. Both routes refuse an unknown parameter in the same way.
- Correction (2027-01-01): the expired exceptions are not renewed, they are no longer needed (#312) → `main` was already merged into the branch; the check ran again, and only this report changed.

## Findings
- The cause is the one read from the code. With the port taken on purpose between the two steps, the four tests that used the old helper failed, each after 517 seconds: the listener that had the port accepted connections and never answered, and each of the hundred tries waited five seconds. In the merge queue the port was free again by then, which would explain the refused connection.
- On Linux, two sockets with `SO_REUSEADDR` may hold one port while neither listens, but the system never picks such a port for a program that asks for any free one. Seen with a throwaway test: 28,230 listeners opened on port 0, until none was left, did not get the held port; the next one got it once it was released.

## Open points
- Something that names the reserved port itself, and answers `200` on `/healthz` before the program has tried to listen, would still pass for it. No test does that, and closing it needs a line in the logs.
- On macOS, which is expected to work and not tested (ADR-0088), the reservation was not tried.
- `backend/tests/database/test_shutdown.py`, `scripts/tests/test_image.py` and `scripts/tests/test_services.py` have a `free_port` that releases the port too. They are not changed here.

## How to check
- `mise run setup:rust`, then `mise run lint:rust` and `mise run test:rust`.
- In `backend-rust/`: `mise exec -- cargo nextest run -p app --test serve --locked --stress-count 50`.
- The first commit of the branch holds the old behavior: there, the two tests of the module `starting` fail (one takes about nine minutes).

## Verification
The fast check first failed on `exception-dates` alone: five exceptions of `.trivyignore`, for the packages of the Python base image, had expired on 2026-12-31, on `main` too. Pull request #312 removed them, and the job passes since `main` was merged into this branch.
On that merge, the check passed every job, `lint:rust`, `test:rust`, conformance and the smoke test included, except one backend test out of 1,864: `test_no_transaction_is_open_while_a_job_waits_on_an_external_call`. It is known to fail now and then under load (report `MOB/S4_2026-12-25-0610Z_none_bearer-requests-without-origin.md`), this branch changes nothing in `backend/`, and the test then passed 20 times out of 20 alone. The check ran once more with this report added, and every job it ran passed. Left to GitHub's CI: dependencies, services, compatibility, image, image-scan and the whole end-to-end suite.
Red tests: on the old behavior, the two new tests failed (a timeout, and "Connection refused" in place of the program's reason) and the eight others passed. The arbiter approved the new tests and asked for one change in a moved test, the marker sent to `/readyz`; it was made.
Repetition: the 10 tests of `serve.rs` passed 50 times in a row, in parallel, in 209 seconds (500 passes, no failure).
Review: correctness, design and risk found nothing blocking. Of the general review's three findings, the arbiter rejected one (a bind said to fail on Linux, which passes in every run) and made two minor: endless retries in the new tests, fixed, and another program's answer, under "Open points". The agents' minor findings were taken. No second review of the corrections.
Review after the merge of `main`, on the same code: correctness and risk found nothing in the code, design four minor points. The general review found one, a program that takes the port and sends data without end would hang the start of a test; the arbiter made it minor, since nothing in the repository does that, and approved the new tests again. No code changed.
General review: done, findings in .agent-review/round-1/general-review.md
