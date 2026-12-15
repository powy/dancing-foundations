import { healthLiveness, healthReadiness } from "@app/api-client";
import { describe, expect, it } from "vitest";

describe("the health checks", () => {
  it("CONF-PROC-001: /healthz answers 200 with status ok", async () => {
    const { data, response } = await healthLiveness();

    expect(response?.status).toBe(200);
    expect(data).toEqual({ status: "ok" });
  });

  it("CONF-PROC-002: /readyz answers 200 with status ready while the database answers", async () => {
    const { data, response } = await healthReadiness();

    expect(response?.status).toBe(200);
    expect(data).toEqual({ status: "ready" });
  });
});
