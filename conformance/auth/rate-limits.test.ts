import { authEmailChange, authPasswordReset, authSignIn, authSignUp } from "@app/api-client";
import { beforeEach, describe, expect, it } from "vitest";
import { mailCount, signInAgain, signUpAccount, waitForMail, withSession } from "../src/account.js";
import { FRESH_WINDOW_TIMEOUT, startInFreshWindow } from "../src/windows.js";
import { applicationAddress } from "../src/wrapper.js";

// The rate limits of sign-in, sign-up, password reset and email change (ADR-0085, C02). The stack
// starts the backend from `contract/conformance.env`: the pair limit of a sign-in is 3 in a window
// of 60 seconds, the limit of an email on sign-up and reset is 3, an email change is limited to 3
// per account and 2 per new address, and the limits of the client address are too high for any case
// to meet, since every case shares one address. Each test uses emails of its own, so tests do not
// count against one another.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

const passphrase = "a long passphrase for the suite";
const pairLimit = 3;
const emailLimit = 3;
const windowSeconds = 60;

function newAddress(): string {
  return `person-${crypto.randomUUID()}@example.org`;
}

describe("POST /api/auth/sign-in", () => {
  beforeEach(() => startInFreshWindow(), FRESH_WINDOW_TIMEOUT);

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
    expect(Number(retryAfter)).toBeLessThanOrEqual(windowSeconds);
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

describe("POST /api/auth/email-change", () => {
  const changesPerAccount = 3;
  const changesPerNewAddress = 2;
  // The default window: `conformance.env` sets none.
  const changeWindowSeconds = 3600;
  const ask = (cookie: string, email: string) =>
    authEmailChange({ body: { email }, headers: withSession(cookie) });

  beforeEach(() => startInFreshWindow(), FRESH_WINDOW_TIMEOUT);

  it("CONF-AUTH-052: over the limit of the new address, answers like any other and sends nothing", async () => {
    const account = await signUpAccount();
    const other = await signUpAccount();
    const wanted = newAddress();

    const answers = [];
    for (let attempt = 1; attempt <= changesPerNewAddress; attempt++) {
      answers.push(await ask(account.cookie, wanted));
    }
    answers.push(await ask(other.cookie, wanted));

    for (const [index, { response }] of answers.entries()) {
      expect(response?.status, `attempt ${index + 1}`).toBe(202);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(response?.headers.get("retry-after")).toBeNull();
      expect(await response?.clone().text()).toBe("");
    }
    // The email of a later request is the last the worker sends: by then one more would be there.
    const last = newAddress();
    await ask(other.cookie, last);
    await waitForMail(last, 1);
    await waitForMail(wanted, changesPerNewAddress);
    expect(await mailCount(wanted)).toBe(changesPerNewAddress);
  });

  it("CONF-AUTH-052: over the limit of the account, refuses the next request with a delay", async () => {
    const account = await signUpAccount();
    const other = await signUpAccount();
    const again = await signInAgain(account);

    for (let attempt = 1; attempt <= changesPerAccount; attempt++) {
      const { response } = await ask(account.cookie, newAddress());
      expect(response?.status, `attempt ${attempt}`).toBe(202);
    }
    const { response, error } = await ask(again.cookie ?? "", newAddress());

    expect(response?.status).toBe(429);
    expect((error as unknown as { code: string }).code).toBe("too_many_requests");
    expect(response?.headers.get("cache-control")).toBe("no-store");
    const retryAfter = response?.headers.get("retry-after") ?? "";
    expect(retryAfter).toMatch(/^[1-9][0-9]*$/);
    expect(Number(retryAfter)).toBeLessThanOrEqual(changeWindowSeconds);
    expect((await ask(other.cookie, newAddress())).response?.status).toBe(202);
  });
});
