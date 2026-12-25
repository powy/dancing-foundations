import { authPasswordReset, authSignIn, authSignUp } from "@app/api-client";
import { beforeEach, describe, expect, it } from "vitest";
import {
  FRESH_WINDOW_TIMEOUT_MS,
  startInFreshWindow,
  WINDOW_SECONDS,
} from "../src/rate-windows.js";
import { applicationAddress } from "../src/wrapper.js";

// The rate limits of sign-in, sign-up and password reset (ADR-0085, C02). The stack starts the
// backend from `contract/conformance.env`: the pair limit of a sign-in is 3 and the limit of an
// email on sign-up and reset is 3, the window of a sign-in is 60 seconds, and the limits of the client
// address are too high for any case to meet, since every case shares one address. Each test uses
// emails of its own, so tests do not count against one another.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

const passphrase = "a long passphrase for the suite";
const pairLimit = 3;
const emailLimit = 3;

function newAddress(): string {
  return `person-${crypto.randomUUID()}@example.org`;
}

describe("POST /api/auth/sign-in", () => {
  // An attempt made after the end of the window would be counted from one again.
  beforeEach(startInFreshWindow, FRESH_WINDOW_TIMEOUT_MS);

  it("CONF-AUTH-013: counts failed attempts and refuses the next one with a delay", async () => {
    const email = newAddress();

    for (let attempt = 1; attempt <= pairLimit; attempt++) {
      const { response } = await authSignIn({
        body: { email, password: passphrase },
        headers: proof,
      });
      expect(response?.status, `attempt ${attempt}`).toBe(401);
    }
    const { response, error } = await authSignIn({
      body: { email, password: passphrase },
      headers: proof,
    });

    expect(response?.status).toBe(429);
    expect((error as unknown as { code: string }).code).toBe("too_many_requests");
    expect(response?.headers.get("cache-control")).toBe("no-store");
    const retryAfter = response?.headers.get("retry-after") ?? "";
    expect(retryAfter).toMatch(/^[1-9][0-9]*$/);
    expect(Number(retryAfter)).toBeLessThanOrEqual(WINDOW_SECONDS);
    expect(response?.headers.get("set-cookie")).toBeNull();
  });

  it("CONF-AUTH-013: counts the email as submitted, normalized, and leaves other emails alone", async () => {
    const email = newAddress();
    for (let attempt = 1; attempt <= pairLimit; attempt++) {
      await authSignIn({ body: { email, password: passphrase }, headers: proof });
    }

    const same = await authSignIn({
      body: { email: `  ${email.toUpperCase()} `, password: passphrase },
      headers: proof,
    });
    const other = await authSignIn({
      body: { email: newAddress(), password: passphrase },
      headers: proof,
    });

    expect(same.response?.status).toBe(429);
    expect(other.response?.status).toBe(401);
  });
});

describe("POST /api/auth/sign-up and POST /api/auth/password-reset", () => {
  it("CONF-AUTH-014: answers a sign-up over the limit of its email like any other", async () => {
    const email = newAddress();

    for (let attempt = 1; attempt <= emailLimit + 2; attempt++) {
      const { response, error } = await authSignUp({ body: { email }, headers: proof });

      expect(response?.status, `attempt ${attempt}`).toBe(202);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(await response?.clone().text()).toBe("");
      expect(error).toBeUndefined();
    }
  });

  it("CONF-AUTH-014: answers a reset over the limit of its email like any other", async () => {
    const email = newAddress();

    for (let attempt = 1; attempt <= emailLimit + 2; attempt++) {
      const { response, error } = await authPasswordReset({ body: { email }, headers: proof });

      expect(response?.status, `attempt ${attempt}`).toBe(202);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(await response?.clone().text()).toBe("");
      expect(error).toBeUndefined();
    }
  });
});
