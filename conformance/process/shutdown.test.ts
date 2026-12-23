import http from "node:http";
import { beforeAll, describe, expect, it } from "vitest";
import { sleep } from "../src/account.js";
import { containerOf, exitOf, sendSignal, start, stateOf } from "../src/containers.js";
import { stoppedProcess } from "../src/instances.js";

// A process that is stopped serves what it is serving, and lets the platform's probe see it go
// (ADR-0080, point 4): readiness fails, the delay of the draining passes with the server still
// accepting connections, a request in progress finishes, and the process exits. The stack has a
// process of its own for it, which these cases stop (`infra/e2e/conformance.yml`); the suite
// signals it through the engine and watches it from outside, the way a load balancer would.
const DRAIN_SECONDS = Number(process.env.CONFORMANCE_STOP_DRAIN_SECONDS);
const START_SECONDS = 40;
const STOP_SECONDS = 25;
// What a stop ends a process with: the exit code, or the signal re-raised once the shutdown is done.
const CLEAN_EXITS = [0, 143];

type Probe = { status: number } | "refused" | "no-answer";

/** `/readyz` on a new connection, so that a refusal is the server's and not a closed reuse. */
function probe(): Promise<Probe> {
  return new Promise((resolve) => {
    const request = http.get(new URL("/readyz", stoppedProcess()), { agent: false }, (response) => {
      response.resume();
      response.on("end", () => resolve({ status: response.statusCode ?? 0 }));
      response.on("error", () => resolve("no-answer"));
    });
    request.setTimeout(1000, () => request.destroy());
    request.on("error", (error: NodeJS.ErrnoException) =>
      resolve(error.code === "ECONNREFUSED" ? "refused" : "no-answer"),
    );
  });
}

async function waitUntilReady(): Promise<void> {
  const deadline = Date.now() + START_SECONDS * 1000;
  for (;;) {
    const answer = await probe();
    if (typeof answer === "object" && answer.status === 200) return;
    if (Date.now() > deadline) throw new Error("the process to stop was not ready in time");
    await sleep(200);
  }
}

interface Finished {
  status?: number | undefined; // absent when the request was cut
  complete: boolean;
  at: number;
}

/**
 * A request that is in progress: its headers and the start of its body are sent, so the
 * application is handling it, and it ends when `finish` is called. A sign-in from the process's
 * own origin, which passes the checks of every request that changes state and then reads its body.
 */
function openRequest(): { finish: () => void; done: Promise<Finished> } {
  let finish: () => void = () => undefined;
  const done = new Promise<Finished>((resolve) => {
    const request = http.request(
      new URL("/api/auth/sign-in", stoppedProcess()),
      {
        method: "POST",
        agent: false,
        headers: {
          "Content-Type": "application/json",
          Origin: new URL(stoppedProcess()).origin,
          "X-CSRF-Protection": "1",
        },
      },
      (response) => {
        response.resume();
        response.on("end", () =>
          resolve({ status: response.statusCode, complete: true, at: Date.now() }),
        );
        response.on("error", () => resolve({ complete: false, at: Date.now() }));
      },
    );
    request.on("error", () => resolve({ complete: false, at: Date.now() }));
    request.write('{"email": "someone@example.com", ');
    finish = () => request.end('"password": "a long passphrase for the suite"}');
  });
  return { finish, done };
}

interface Observed {
  statuses: number[];
  refused: boolean;
  signalAt: number;
  /** When the last connection the process accepted was opened: it still accepted then. */
  lastAcceptedAt: number;
  request: Finished;
  exitCode: number | undefined;
}

async function stopWhileServing(): Promise<Observed> {
  const id = await containerOf("api-stop");
  if (!(await stateOf(id)).running) await start(id);
  await waitUntilReady();

  const request = openRequest();
  await sleep(500); // the application is handling it
  const signalAt = Date.now();
  await sendSignal(id, "SIGTERM");

  const statuses: number[] = [];
  let refused = false;
  let lastAcceptedAt = 0;
  while (Date.now() - signalAt < STOP_SECONDS * 1000) {
    const askedAt = Date.now();
    const answer = await probe();
    if (answer === "refused") {
      refused = true;
      break;
    }
    if (answer !== "no-answer") {
      statuses.push(answer.status);
      // An answer proves the connection was accepted at this time or later. The refused probe's
      // own time would not: the refusal may have begun at any moment since the previous answer.
      lastAcceptedAt = askedAt;
    }
    await sleep(50);
  }

  // The server accepts no connection now: the request that was in progress ends, and answers.
  request.finish();
  const finished = await request.done;
  const state = await exitOf(id, STOP_SECONDS);
  return {
    statuses,
    refused,
    signalAt,
    lastAcceptedAt,
    request: finished,
    exitCode: state.exitCode,
  };
}

describe("stopping a process", () => {
  let observed: Observed;

  beforeAll(async () => {
    observed = await stopWhileServing();
  }, 120_000);

  it("CONF-PROC-003: fails /readyz before it refuses connections, and keeps failing it", () => {
    expect(observed.statuses, "readiness never failed before the refusal").toContain(503);
    const firstFailure = observed.statuses.indexOf(503);
    expect(new Set(observed.statuses.slice(firstFailure))).toEqual(new Set([503]));
    expect(observed.refused, "the connections were never refused").toBe(true);
  });

  it("CONF-PROC-004: keeps accepting connections for the draining delay after the signal", () => {
    expect(observed.refused, "the connections were never refused").toBe(true);
    const accepting = (observed.lastAcceptedAt - observed.signalAt) / 1000;
    expect(accepting).toBeGreaterThanOrEqual(DRAIN_SECONDS - 0.3);
  });

  it("CONF-PROC-005: lets a request that is in progress finish after connections are refused", () => {
    expect(observed.request.complete, "the request was cut").toBe(true);
    // The answer of a sign-in of an unknown address, which the process gave after its body came.
    expect(observed.request.status).toBe(401);
  });

  it("CONF-PROC-006: exits cleanly once the shutdown is done", () => {
    expect(CLEAN_EXITS).toContain(observed.exitCode);
  });
});
