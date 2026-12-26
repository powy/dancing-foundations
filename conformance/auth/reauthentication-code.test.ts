import { beforeAll, describe, expect, it } from "vitest";
import {
  mailsTo,
  newAddress,
  sessionCookieOf,
  signUpAccount,
  sleep,
  tokenInMail,
  waitForMail,
} from "../src/account.js";
import { subjectIn } from "../src/emails.js";
import { plainFetch } from "../src/http.js";
import { call, proofFor } from "../src/instances.js";
import { atProvider, giveBack, start } from "../src/provider.js";
import { applicationAddress } from "../src/wrapper.js";

// Re-authentication by an emailed code (ADR-0070, point 1), for an account that has no password.
// Such an account is made through the mock provider's issuer `new-person`, whose one address no
// other case uses. The issuer has that one address, so its two cases share one account (against
// rule 9 of ADR-0124) and count together what they ask of its limits, both 3 in
// `contract/conformance.env`.
const ASK = "/api/auth/reauthenticate/code";
const COMPLETE = "/api/auth/reauthenticate/code/complete";
const NEW_PERSON = "new-person@example.org";
const ACCOUNT_LIMIT = 3;
const SUBMIT_WINDOW_SECONDS = 900;
const ASK_WINDOW_SECONDS = 3600;
// More than the longest life of a session of the stack (60 seconds) and the wait for an email.
const COUNTING_SECONDS = 90;
const SUBJECT = "Your confirmation code for %(application)s";

type Browser = { base: string; cookie?: string };

function post(browser: Browser, path: string, body: unknown): Promise<Response> {
  return call(browser.base, path, {
    method: "POST",
    headers: {
      ...proofFor(browser.base),
      "Content-Type": "application/json",
      ...(browser.cookie === undefined ? {} : { Cookie: browser.cookie }),
    },
    body: JSON.stringify(body),
  });
}

async function expectRefused(response: Response, status: number, code: string): Promise<void> {
  expect(response.status).toBe(status);
  expect(((await response.json()) as { code: string }).code).toBe(code);
  expect(response.headers.get("cache-control")).toBe("no-store");
}

function expectDelay(response: Response, windowSeconds: number): void {
  const retryAfter = response.headers.get("retry-after") ?? "";
  expect(retryAfter).toMatch(/^[1-9][0-9]*$/);
  expect(Number(retryAfter)).toBeLessThanOrEqual(windowSeconds);
}

function cookiePair(response: Response, name: string): string {
  const line = response.headers.getSetCookie().find((entry) => entry.startsWith(`${name}=`));
  if (line === undefined) throw new Error(`no ${name} cookie`);
  return line.slice(0, line.indexOf(";"));
}

/** An account made through the provider, with the session its sign-up starts. */
async function signUpWithoutPassword(): Promise<Browser> {
  const started = await start("new-person");
  const { base } = started;
  const returned = await giveBack(base, await atProvider(started), started.binding);
  const token = await tokenInMail(NEW_PERSON, "providerSignUp");
  const completed = await post(
    { base, cookie: cookiePair(returned, "__Host-oidc-sign-up") },
    "/api/auth/oidc/sign-up/complete",
    { token, terms_version: "1" },
  );
  expect(completed.status).toBe(201);
  return { base, cookie: sessionCookieOf(completed) as string };
}

describe("re-authentication by an emailed code", () => {
  it("CONF-AUTH-056: is refused without a session, without the CSRF proof and with a malformed body", async () => {
    const nobody = { base: applicationAddress() };

    await expectRefused(await post(nobody, ASK, {}), 401, "unauthenticated");
    await expectRefused(await post(nobody, COMPLETE, { code: "12345678" }), 401, "unauthenticated");
    const { cookie } = await signUpAccount();
    for (const path of [ASK, COMPLETE]) {
      // The API document does not declare `csrf_failed`: the plain request does not look it up.
      const forged = await plainFetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", Cookie: cookie },
        body: JSON.stringify(path === ASK ? {} : { code: "12345678" }),
      });
      expect(forged.status, path).toBe(403);
      expect(((await forged.json()) as { code: string }).code).toBe("csrf_failed");
    }
    const malformed: [string, unknown][] = [
      [ASK, { extra: 1 }],
      [COMPLETE, {}],
      [COMPLETE, { code: "1234567" }],
      [COMPLETE, { code: "123456789" }],
      [COMPLETE, { code: "1234567a" }],
      [COMPLETE, { code: 12345678 }],
      [COMPLETE, { code: "12345678", extra: 1 }],
    ];
    for (const [path, body] of malformed) {
      const response = await post({ ...nobody, cookie }, path, body);
      expect(response.status, JSON.stringify(body)).toBe(422);
      expect(((await response.json()) as { code: string }).code).toBe("validation_failed");
    }
  });

  it("CONF-AUTH-056: is refused to an account that has a password, which is sent no email", async () => {
    const account = await signUpAccount(newAddress());
    const browser = { base: applicationAddress(), cookie: account.cookie };
    const before = (await mailsTo(account.email)).length;

    await expectRefused(await post(browser, ASK, {}), 403, "password_required");
    await expectRefused(
      await post(browser, COMPLETE, { code: "12345678" }),
      403,
      "password_required",
    );

    // Emails leave in the order they are queued: once a later one arrived, none was left behind.
    const later = await signUpAccount(newAddress());
    await waitForMail(later.email, 1);
    expect((await mailsTo(account.email)).length).toBe(before);
  });
});

// The windows are fixed, and the hour starts with a quarter of an hour: one wait covers both. It
// comes before the sign-up, since a session of the stack does not live as long as the wait.
async function startInFreshWindow(): Promise<void> {
  const left = SUBMIT_WINDOW_SECONDS - ((Date.now() / 1000) % SUBMIT_WINDOW_SECONDS);
  if (left < COUNTING_SECONDS) await sleep((left + 0.5) * 1000);
}

describe("an account with no password", () => {
  let browser: Browser;
  let asked = 0;
  let submitted = 0;

  function ask(body: unknown): Promise<Response> {
    asked += 1;
    return post(browser, ASK, body);
  }

  function giveCode(code: string): Promise<Response> {
    submitted += 1;
    return post(browser, COMPLETE, { code });
  }

  beforeAll(
    async () => {
      await startInFreshWindow();
      browser = await signUpWithoutPassword();
    },
    60_000 + COUNTING_SECONDS * 1000,
  );

  it("CONF-AUTH-057: is sent a code in its language, which proves its identity once", async () => {
    const answer = await ask({ language: "fr" });
    expect(answer.status).toBe(202);
    expect(await answer.text()).toBe("");
    expect(answer.headers.get("cache-control")).toBe("no-store");
    await waitForMail(NEW_PERSON, 2);
    const mail = (await mailsTo(NEW_PERSON)).at(-1);
    expect(mail?.recipients).toEqual([NEW_PERSON]);
    expect(mail?.subject).toBe(subjectIn("fr", SUBJECT));
    const code = mail?.text.match(/(?<!\d)\d{8}(?!\d)/)?.[0] as string;
    expect(code).toBeDefined();

    const wrong = code === "00000000" ? "00000001" : "00000000";
    await expectRefused(await giveCode(wrong), 403, "incorrect_code");
    const right = await giveCode(code);
    expect(right.status).toBe(204);
    expect(right.headers.get("cache-control")).toBe("no-store");
    await expectRefused(await giveCode(code), 403, "incorrect_code");
  }, 45_000);

  it("CONF-AUTH-058: is refused with a delay over the limit of either request", async () => {
    // What the case above did not use up, when it ran.
    while (submitted < ACCOUNT_LIMIT) {
      await expectRefused(await giveCode("00000000"), 403, "incorrect_code");
    }
    const overSubmitted = await giveCode("00000000");
    await expectRefused(overSubmitted, 429, "too_many_requests");
    expectDelay(overSubmitted, SUBMIT_WINDOW_SECONDS);

    while (asked < ACCOUNT_LIMIT) {
      expect((await ask({})).status, `request ${asked}`).toBe(202);
    }
    const overAsked = await ask({});
    await expectRefused(overAsked, 429, "too_many_requests");
    expectDelay(overAsked, ASK_WINDOW_SECONDS);
  });
});
