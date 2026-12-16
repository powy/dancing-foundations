import { authEmailChange, authEmailChangeComplete } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// Email change (C02, ADR-0070). A session needs an account, which needs a link in an email, and
// this stack has no mail server: what is proved here is what a client sees without a session or
// with a link it cannot have. The other side is in `CASE-AUTH-013` and `CASE-AUTH-014`.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };
const json = { ...proof, "Content-Type": "application/json" };

describe("POST /api/auth/email-change", () => {
  it("CONF-AUTH-010: answers 401 unauthenticated, no-store, when the request has no session", async () => {
    const { response, error } = await authEmailChange({
      body: { email: "new@example.org" },
      headers: proof,
    });

    expect(response?.status).toBe(401);
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-010: refuses a request without the CSRF proof", async () => {
    const response = await plainFetch("/api/auth/email-change", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: "new@example.org" }),
    });

    expect(response.status).toBe(403);
    expect(((await response.json()) as { code: string }).code).toBe("csrf_failed");
  });
});

describe("POST /api/auth/email-change/complete", () => {
  it("CONF-AUTH-010: answers 400 invalid_link for a token that is unknown or not a token", async () => {
    const answers = [];
    for (const token of ["not-a-token", "A".repeat(43)]) {
      const { response, error } = await authEmailChangeComplete({
        body: { token },
        headers: proof,
      });
      answers.push([response?.status, (error as { code: string }).code]);
    }

    expect(answers).toEqual([
      [400, "invalid_link"],
      [400, "invalid_link"],
    ]);
  });

  it("CONF-AUTH-010: refuses a body with a missing or unknown field", async () => {
    const bodies = [{}, { token: "A".repeat(43), extra: 1 }];
    for (const body of bodies) {
      const response = await plainFetch("/api/auth/email-change/complete", {
        method: "POST",
        headers: json,
        body: JSON.stringify(body),
      });

      expect(response.status, JSON.stringify(body)).toBe(422);
      expect(((await response.json()) as { code: string }).code).toBe("validation_failed");
    }
  });

  it("CONF-AUTH-010: refuses a request without the CSRF proof", async () => {
    const response = await plainFetch("/api/auth/email-change/complete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: "A".repeat(43) }),
    });

    expect(response.status).toBe(403);
    expect(((await response.json()) as { code: string }).code).toBe("csrf_failed");
  });
});
