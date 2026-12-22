import { describe, expect, it } from "vitest";
import { containerOf, exitOf, logsOf, sendSignal, start, stateOf } from "../src/containers.js";

// A process refuses to start on a database it must not serve (ADR-0080): it exits with a failure
// and never keeps running on it. The stack makes one database for each way a start is refused
// and a process of the image on each (`infra/e2e/conformance.yml`); the suite starts the process
// and reads how it ended. A control process, on a database that is right, runs on the same server
// with the same roles: without it, a refusal could be any failure of the server or its address.
const REFUSAL_SECONDS = 60;
const HEALTHY_SECONDS = 60;

async function seeHowItEnds(service: string): Promise<string> {
  const id = await containerOf(service);
  await start(id);
  const ended = await exitOf(id, REFUSAL_SECONDS);
  // What the process said, for whoever reads a failure.
  expect(ended.exitCode, await logsOf(id)).not.toBe(0);
  return id;
}

describe("starting on a database it must not serve", () => {
  it("CONF-PROC-007: refuses a database that was never migrated", async () => {
    await seeHowItEnds("api-unmigrated");
  }, 90_000);

  it("CONF-PROC-008: refuses a database that is behind the code", async () => {
    await seeHowItEnds("api-behind");
  }, 90_000);

  it("CONF-PROC-009: refuses a database that belongs to another project", async () => {
    await seeHowItEnds("api-other-project");
  }, 90_000);

  it("CONF-PROC-010: starts on a database that is right, on the same server and with the same roles", async () => {
    const id = await containerOf("api-refusals-control");
    await start(id);
    const deadline = Date.now() + HEALTHY_SECONDS * 1000;
    let state = await stateOf(id);
    while (state.health !== "healthy" && state.running && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 500));
      state = await stateOf(id);
    }
    const said = await logsOf(id);
    await sendSignal(id, "SIGTERM").catch(() => undefined);
    expect(state.health, said).toBe("healthy");
  }, 120_000);
});
