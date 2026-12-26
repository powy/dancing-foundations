import { authSignIn } from "@app/api-client";
import { beforeAll, describe, expect, it } from "vitest";
import { newAddress } from "../src/account.js";
import {
  authenticatorCode,
  cookieSetBy,
  type EnrolledOperator,
  enrollOperator,
  giveCode,
  givePassword,
  PENDING,
  readSession,
  refusalOf,
  SESSION,
  WITH_INVITATIONS,
} from "../src/operators.js";
import { startInFreshWindow } from "../src/windows.js";
import { applicationAddress } from "../src/wrapper.js";

// The limits of ADR-0116, which the stack leaves at their defaults: five attempts in 15 minutes.
const LIMIT = 5;
const WINDOW_SECONDS = 900;
// `APP_RATE_LIMIT_SIGN_IN_PAIR_MAX` of `contract/conformance.env`, the public sign-in's own limit.
const PUBLIC_LIMIT = 3;
const WRONG = "another-long-passphrase-8";
const UNAUTHENTICATED = { status: 401, cookies: [], body: { code: "unauthenticated" } };

async function expectLimited(answer: Response): Promise<void> {
  const retryAfter = answer.headers.get("retry-after") ?? "";
  expect(retryAfter).toMatch(/^[1-9][0-9]*$/);
  expect(Number(retryAfter)).toBeLessThanOrEqual(WINDOW_SECONDS);
  expect(answer.headers.get("cache-control")).toBe("no-store");
  expect(await refusalOf(answer)).toMatchObject({
    status: 429,
    cookies: [],
    body: { code: "too_many_requests" },
  });
}

async function publicSignInStatus(email: string): Promise<number | undefined> {
  const origin = new URL(applicationAddress()).origin;
  const { response } = await authSignIn({
    body: { email, password: WRONG },
    headers: { Origin: origin, "X-CSRF-Protection": "1" },
  });
  return response?.status;
}

describe("the limits on an operator's attempts", () => {
  let attacked: EnrolledOperator;
  let other: EnrolledOperator;

  beforeAll(async () => {
    [attacked, other] = await Promise.all([enrollOperator(), enrollOperator()]);
  }, WITH_INVITATIONS);

  it(
    "CONF-OPS-013: refuses the sixth password of an operator, right or wrong, and nobody else's",
    async () => {
      await startInFreshWindow(WINDOW_SECONDS);
      const pending = cookieSetBy(await givePassword(attacked.email), PENDING);
      const code = attacked.recoveryCodes[0] ?? "";
      const session = cookieSetBy(await giveCode(pending, "recovery_code", code), SESSION);

      // The right password above was the first attempt.
      for (let attempt = 2; attempt <= LIMIT; attempt++) {
        const refused = await givePassword(attacked.email, WRONG);
        expect(await refusalOf(refused), `attempt ${attempt}`).toMatchObject(UNAUTHENTICATED);
      }
      await expectLimited(await givePassword(attacked.email));
      await expectLimited(await givePassword(attacked.email.toUpperCase()));

      expect((await readSession({ Cookie: session })).status).toBe(200);
      expect((await givePassword(other.email)).status).toBe(204);
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-013: refuses the sixth attempt with an address no operator has in the same way",
    async () => {
      await startInFreshWindow(WINDOW_SECONDS);
      const nobody = newAddress();

      for (let attempt = 1; attempt <= LIMIT; attempt++) {
        const refused = await givePassword(nobody, WRONG);
        expect(await refusalOf(refused), `attempt ${attempt}`).toMatchObject(UNAUTHENTICATED);
      }
      await expectLimited(await givePassword(nobody, WRONG));
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-014: refuses the sixth code of an operator, whichever kinds the five wrong ones were",
    async () => {
      await startInFreshWindow(WINDOW_SECONDS);
      const pending = cookieSetBy(await givePassword(other.email), PENDING);
      const [code = ""] = other.recoveryCodes;
      const nearby = [-1, 0, 1, 2].map((steps) => authenticatorCode(other.secret, steps));
      const candidates = ["000000", "111111", "222222", "333333", "444444"];
      const wrongCode = candidates.find((candidate) => !nearby.includes(candidate)) ?? "";

      for (const [factor, wrong] of [
        ["recovery_code", "AAAA-AAAA-AAAA-AAAA-AAAA-AAAA"],
        ["totp", ""],
        ["totp", wrongCode],
        ["recovery_code", authenticatorCode(other.secret, 1)],
        ["recovery_code", ""],
      ] as const) {
        expect(await refusalOf(await giveCode(pending, factor, wrong))).toMatchObject({
          status: 403,
          body: { code: "incorrect_second_factor" },
        });
      }
      await expectLimited(await giveCode(pending, "recovery_code", code));
      const second = cookieSetBy(await givePassword(other.email), PENDING);
      await expectLimited(await giveCode(second, "recovery_code", code));
      await expectLimited(await giveCode(second, "totp", authenticatorCode(other.secret, 1)));
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-015: counts the public sign-in and the operators' apart, whichever comes first",
    async () => {
      // One wait for both: each end of the operators' window is also one of the public sign-in's,
      // which is shorter.
      await startInFreshWindow();
      const reachPublicLimit = async (email: string): Promise<void> => {
        for (let attempt = 1; attempt <= PUBLIC_LIMIT; attempt++) {
          expect(await publicSignInStatus(email), `public attempt ${attempt}`).toBe(401);
        }
        expect(await publicSignInStatus(email)).toBe(429);
      };
      const reachOperatorLimit = async (email: string): Promise<void> => {
        for (let attempt = 1; attempt <= LIMIT; attempt++) {
          const refused = await givePassword(email, WRONG);
          expect(refused.status, `operator attempt ${attempt}`).toBe(401);
        }
        await expectLimited(await givePassword(email, WRONG));
      };

      const publicFirst = newAddress();
      await reachPublicLimit(publicFirst);
      await reachOperatorLimit(publicFirst);
      const operatorsFirst = newAddress();
      await reachOperatorLimit(operatorsFirst);
      await startInFreshWindow();
      await reachPublicLimit(operatorsFirst);
    },
    WITH_INVITATIONS,
  );
});
