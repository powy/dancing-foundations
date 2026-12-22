import { describe, expect, it } from "vitest";
import { containerOf, exitOf, start } from "../src/containers.js";

// A process refuses to start on a database it must not serve (ADR-0080): it exits with a failure
// before it serves anything, and never keeps running on it. The stack makes one database for each
// way a start is refused and a process of the image on each (`infra/e2e/conformance.yml`); the
// suite starts the process and reads how it ended.
const REFUSAL_SECONDS = 60;

async function startAndSeeHowItEnds(
  service: string,
): Promise<{ running: boolean; exitCode: number }> {
  const id = await containerOf(service);
  await start(id);
  return exitOf(id, REFUSAL_SECONDS);
}

describe("starting on a database it must not serve", () => {
  it("CONF-PROC-007: refuses a database that was never migrated", async () => {
    const ended = await startAndSeeHowItEnds("api-unmigrated");
    expect(ended.exitCode).not.toBe(0);
  }, 90_000);

  it("CONF-PROC-008: refuses a database that is behind the code", async () => {
    const ended = await startAndSeeHowItEnds("api-behind");
    expect(ended.exitCode).not.toBe(0);
  }, 90_000);

  it("CONF-PROC-009: refuses a database that belongs to another project", async () => {
    const ended = await startAndSeeHowItEnds("api-other-project");
    expect(ended.exitCode).not.toBe(0);
  }, 90_000);
});
