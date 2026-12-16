import { authSignIn, authSignOut } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// Sign-in and sign-out (C02, ADR-0018, ADR-0019). An account needs a link in an email and this
// stack has no mail server yet: what is proved here is what a client sees without an account.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

const passphrase = "a long passphrase for the suite";

function newAddress(): string {
  return `person-${crypto.randomUUID()}@example.org`;
}

describe("POST /api/auth/sign-in", () => {
  it("CONF-AUTH-004: refuses an unknown address, a non-address and any password alike", async () => {
    const answers = [];
    for (const email of [newAddress(), `  ${newAddress().toUpperCase()} `, "not an address"]) {
      const { response, error } = await authSignIn({
        body: { email, password: passphrase },
        headers: proof,
      });

      expect(response?.status, email).toBe(401);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(response?.headers.get("set-cookie")).toBeNull();
      answers.push({ ...(error as object), request_id: undefined });
    }
    expect(answers[1]).toEqual(answers[0]);
    expect(answers[2]).toEqual(answers[0]);
    expect((answers[0] as unknown as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-004: refuses a body with a missing or unknown field, or a password too long", async () => {
    const bodies = [
      { email: newAddress() },
      { email: newAddress(), password: passphrase, extra: 1 },
      { email: newAddress(), password: passphrase.repeat(40) },
    ];
    for (const body of bodies) {
      const response = await plainFetch("/api/auth/sign-in", {
        method: "POST",
        headers: { ...proof, "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });

      expect(response.status, JSON.stringify(body)).toBe(422);
      expect(((await response.json()) as { code: string }).code).toBe("validation_failed");
    }
  });

  it("CONF-AUTH-006: is refused without the proof of the application's own origin", async () => {
    const { response, error } = await authSignIn({
      body: { email: newAddress(), password: passphrase },
    });

    expect(response?.status).toBe(403);
    expect((error as unknown as { code: string }).code).toBe("csrf_failed");
  });
});

describe("POST /api/auth/sign-out", () => {
  it("CONF-AUTH-005: answers 204 with no body and clears the cookie, with or without a session", async () => {
    for (const cookie of [undefined, "session=not-a-token", `__Host-session=${"A".repeat(43)}`]) {
      const { response, error } = await authSignOut({
        headers: cookie === undefined ? proof : { ...proof, Cookie: cookie },
      });

      expect(response?.status).toBe(204);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(await response?.clone().text()).toBe("");
      expect(response?.headers.get("set-cookie")).toMatch(/Max-Age=0/);
      expect(error).toBeUndefined();
    }
  });

  it("CONF-AUTH-006: is refused without the proof of the application's own origin", async () => {
    const { response, error } = await authSignOut();

    expect(response?.status).toBe(403);
    expect((error as unknown as { code: string }).code).toBe("csrf_failed");
  });
});
