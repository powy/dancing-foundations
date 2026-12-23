import { describe, expect, it } from "vitest";
import { mailsTo, newAddress, sleep, waitForMail } from "../src/account.js";
import { call, proofFor, secondProcess } from "../src/instances.js";
import { applicationAddress } from "../src/wrapper.js";

// The limits of ADR-0085 are counted in the database, so two processes share them (CTR-R28): an
// attempt made to one process counts for the other. The stack starts two processes of the image on
// one database, and `contract/conformance.env` gives both the same small limits: a pair limit of 3
// for a sign-in and a limit of 3 for the email of a sign-up or a reset.
const PAIR_LIMIT = 3;
const EMAIL_LIMIT = 3;
const WINDOW_SECONDS = 60;
const passphrase = "a long passphrase for the suite";

function signInTo(base: string, email: string): Promise<Response> {
  return call(base, "/api/auth/sign-in", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...proofFor(base) },
    body: JSON.stringify({ email, password: passphrase }),
  });
}

function asRequestTo(base: string, path: string, email: string): Promise<Response> {
  return call(base, path, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...proofFor(base) },
    body: JSON.stringify({ email }),
  });
}

// A window is fixed and starts on a multiple of its length (the sign-up window is longer than a
// minute, and a multiple of it): a case that counts must not straddle
// the end of one, so it starts only when most of the current one is left.
async function startInFreshWindow(): Promise<void> {
  const left = WINDOW_SECONDS - ((Date.now() / 1000) % WINDOW_SECONDS);
  if (left < 15) await sleep((left + 0.5) * 1000);
}

// The wait for a fresh window alone may take 15 seconds of the suite's 20: a case that waits has
// the time of its requests on top of it.
const COUNTING_TIMEOUT = 20_000 + 15_500;

describe("limits across two processes", () => {
  it(
    "CONF-AUTH-043: counts the failed sign-ins of one email made to both processes together",
    async () => {
      await startInFreshWindow();
      const email = newAddress();
      const first = applicationAddress();
      const second = secondProcess();

      // The attempts take turns, so neither process alone ever reaches the limit.
      for (let attempt = 0; attempt < PAIR_LIMIT; attempt++) {
        const answer = await signInTo(attempt % 2 === 0 ? first : second, email);
        expect(answer.status, `attempt ${attempt + 1}`).toBe(401);
      }

      for (const base of [first, second]) {
        const refused = await signInTo(base, email);
        expect(refused.status, base).toBe(429);
        expect(refused.headers.get("retry-after")).toMatch(/^[1-9][0-9]*$/);
        expect((await refused.json()).code).toBe("too_many_requests");
      }
    },
    COUNTING_TIMEOUT,
  );

  it(
    "CONF-AUTH-043: leaves another email alone on both processes",
    async () => {
      await startInFreshWindow();
      const used = newAddress();
      for (let attempt = 0; attempt < PAIR_LIMIT; attempt++) {
        await signInTo(attempt % 2 === 0 ? applicationAddress() : secondProcess(), used);
      }

      expect((await signInTo(secondProcess(), used)).status).toBe(429);
      for (const base of [applicationAddress(), secondProcess()]) {
        expect((await signInTo(base, newAddress())).status, base).toBe(401);
      }
    },
    COUNTING_TIMEOUT,
  );

  it(
    "CONF-AUTH-044: counts the sign-up requests of one email made to both processes together, answering all alike",
    async () => {
      await startInFreshWindow();
      const email = newAddress();
      const bases = [applicationAddress(), secondProcess()];

      for (let attempt = 0; attempt < EMAIL_LIMIT + 2; attempt++) {
        const answer = await asRequestTo(bases[attempt % 2] as string, "/api/auth/sign-up", email);
        expect(answer.status, `attempt ${attempt + 1}`).toBe(202);
      }

      // Three emails are sent, however the requests were shared out, and no fourth: the email of a
      // request made after them is the last the worker sends, and by then a fourth would be there.
      const last = newAddress();
      await asRequestTo(applicationAddress(), "/api/auth/sign-up", last);
      await waitForMail(last, 1);
      await waitForMail(email, EMAIL_LIMIT);
      expect(await mailsTo(email)).toHaveLength(EMAIL_LIMIT);
    },
    COUNTING_TIMEOUT,
  );
});
