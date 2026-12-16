import { authSignOutEverywhere } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// Sign out everywhere (C02, ADR-0018). A session needs an account, which needs a link in an email,
// and this stack has no mail server: what is proved here is what a client sees without a session.
// The other side is in `CASE-AUTH-015`.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

describe("POST /api/auth/sign-out-everywhere", () => {
  it("CONF-AUTH-011: answers 401 unauthenticated, no-store, when the request has no session", async () => {
    const { response, error } = await authSignOutEverywhere({ headers: proof });

    expect(response?.status).toBe(401);
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-011: answers 401 for a session token that is unknown or not a token", async () => {
    const answers = [];
    for (const token of ["not-a-token", "A".repeat(43)]) {
      const response = await plainFetch("/api/auth/sign-out-everywhere", {
        method: "POST",
        headers: { ...proof, Cookie: `session=${token}` },
      });
      answers.push([response.status, ((await response.json()) as { code: string }).code]);
    }

    expect(answers).toEqual([
      [401, "unauthenticated"],
      [401, "unauthenticated"],
    ]);
  });

  it("CONF-AUTH-011: refuses a request without the CSRF proof", async () => {
    const response = await plainFetch("/api/auth/sign-out-everywhere", { method: "POST" });

    expect(response.status).toBe(403);
    expect(((await response.json()) as { code: string }).code).toBe("csrf_failed");
  });
});
