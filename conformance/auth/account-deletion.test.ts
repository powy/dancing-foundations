import { accountDelete } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// Deleting an account (C08, ADR-0072). A session needs an account, which needs a link in an email,
// and this stack has no mail server: what is proved here is what a client sees without a session.
// The other side is in `CASE-AUTH-023` to `CASE-AUTH-026`.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

describe("POST /api/account/delete", () => {
  it("CONF-AUTH-029: answers 401 unauthenticated, no-store, when the request has no session", async () => {
    const { response, error } = await accountDelete({ headers: proof, body: {} });

    expect(response?.status).toBe(401);
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-029: refuses a request without the CSRF proof", async () => {
    const response = await plainFetch("/api/account/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });

    expect(response.status).toBe(403);
    expect(((await response.json()) as { code: string }).code).toBe("csrf_failed");
  });
});
