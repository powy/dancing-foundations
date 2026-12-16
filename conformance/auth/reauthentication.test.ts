import { authReauthenticate } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// Re-authentication (ADR-0070, point 1). A session needs an account, which needs a link in an
// email, and this stack has no mail server: what is proved here is what a client sees without a
// session. The other side is in the end-to-end suite and in `CASE-AUTH-012`.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

const passphrase = "a long passphrase for the suite";

describe("POST /api/auth/reauthenticate", () => {
  it("CONF-AUTH-009: answers 401 unauthenticated, no-store, when the request has no session", async () => {
    const { response, error } = await authReauthenticate({
      body: { password: passphrase },
      headers: proof,
    });

    expect(response?.status).toBe(401);
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-009: refuses a body with a missing or unknown field, or a password too long", async () => {
    const bodies = [{}, { password: passphrase, extra: 1 }, { password: passphrase.repeat(40) }];
    for (const body of bodies) {
      const response = await plainFetch("/api/auth/reauthenticate", {
        method: "POST",
        headers: { ...proof, "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });

      expect(response.status, JSON.stringify(body)).toBe(422);
      expect(((await response.json()) as { code: string }).code).toBe("validation_failed");
    }
  });

  it("CONF-AUTH-009: refuses a request without the CSRF proof", async () => {
    const response = await plainFetch("/api/auth/reauthenticate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: passphrase }),
    });

    expect(response.status).toBe(403);
    expect(((await response.json()) as { code: string }).code).toBe("csrf_failed");
  });
});
