# ADR-0214: The conformance suite signals and starts the stack's processes through the container engine

- **Status:** Proposed
- **Date:** 2026-12-22
- **Topic:** Testing
- **Related:** completes ADR-0124 (rule 10: process-level cases in the suite), ADR-0080 (the ordered shutdown and the start-up refusals), CTR-R24, CTR-R30

## Context

ADR-0124 rule 10 puts two proofs of ADR-0080 in the suite: on a stop, `/readyz` fails before connections are refused and a request in progress completes; and the backend refuses to start on a database that is behind or belongs to another project. No request shows either: the first needs a signal sent to a process and its exit read, the second needs a process that ends on purpose and its exit code. The suite runs in a container of its own, with addresses only and no database access (CTR-R24).

## Decision

- **The suite is given the container engine's socket** and the stack's name, and finds a container by the service name of its Compose file (its labels). It sends `SIGTERM` to one (`conformance/src/containers.ts`) and reads the state of others, with plain HTTP over the socket: no engine client library and no command-line tool in the suite's image.
- **Each case has a process of its own**, never the application's: `api-stop`, which the shutdown cases stop (not behind the proxy, so its address is the one that refuses connections), and three processes of the image started on three databases that are wrong on purpose (never migrated, behind, another project's), made on a second database server of the stack by a one-shot service. Those services are in a Compose profile, so the stack's wait never sees a process that ends on purpose; the harness creates them and the suite starts them.
- **A backend is measured the same way**: the cases name only the exit and the behavior of a process of its image, so another backend's image is another `IMAGE`.
- **The socket stays inside the test stack**: the suite's container is disposable, on the end-to-end stack's private network, and the stack is removed after the run whatever its result (AGENTS.md, Images).

## Alternatives considered

- **Run the cases from the host, with the Docker command line** (as the pytest harness does): the suite would no longer be one Node project run in one container, and a derived project without that harness could not run it.
- **Give the suite a database address to make the wrong databases**: forbidden by CTR-R24 and by the test that checks the suite names no database.
- **Test only in the backend's own tests** (the pytest shutdown test): kept as the accepted duplicate (CTR-D24), but it proves the reference, not another backend.

## Consequences

A process in the suite's container can control every container of the stack: acceptable for a disposable test stack, never for a stack that holds anything else. The suite needs the socket's group (`DOCKER_GID`) on a host where the socket is not world-writable. The cases cost about two minutes: the start-up refusals each wait for a real process to start and fail.
