import { beforeAll, describe, expect, it } from "vitest";
import { call, operatorProcess, proofFor } from "../src/instances.js";
import {
  attributesOf,
  authenticatorCode,
  cookieSetBy,
  type EnrolledOperator,
  enrollOperator,
  givePassword,
  openSession,
  PENDING,
  post,
  readSession,
  refusalOf,
  SESSION,
  STRICT,
  WITH_INVITATIONS,
} from "../src/operators.js";
import { startInFreshWindow } from "../src/windows.js";

// The limit of ADR-0116, which the stack leaves at its default: five attempts in 15 minutes.
const LIMIT = 5;
const WINDOW_SECONDS = 900;
const WRONG_CODE = "AAAA-AAAA-AAAA-AAAA-AAAA-AAAA";
const INCORRECT = { status: 403, cookies: [], body: { code: "incorrect_second_factor" } };
const SESSION_REQUIRED = {
  status: 401,
  cookies: [],
  body: { code: "operator_session_required" },
};

type Shown = { second_factor_proved_at: string };

const proveAgain = (cookie: string | undefined, second_factor: string, code: string) =>
  post("step-up", { second_factor, code }, cookie);

async function shownWith(cookie: string): Promise<Shown> {
  return (await (await readSession({ Cookie: cookie })).json()) as Shown;
}

describe("the fresh proof of an operator", () => {
  // One operator for the proofs, one whose attempts are used up.
  let operator: EnrolledOperator;
  let limited: EnrolledOperator;

  beforeAll(async () => {
    [operator, limited] = await Promise.all([enrollOperator(), enrollOperator()]);
  }, WITH_INVITATIONS);

  it(
    "CONF-OPS-016: renews the proof and the token with a right code, and nothing with a wrong one",
    async () => {
      await startInFreshWindow(WINDOW_SECONDS);
      const [signIn = "", again = ""] = operator.recoveryCodes;
      const session = await openSession(operator, signIn);
      const before = await shownWith(session);

      // A used code, and one of the other kind.
      for (const [factor, wrong] of [
        ["recovery_code", signIn],
        ["totp", again],
      ] as const) {
        expect(await refusalOf(await proveAgain(session, factor, wrong))).toMatchObject(INCORRECT);
      }
      expect(await shownWith(session)).toEqual(before);

      let last = before;
      let cookie = session;
      for (const [factor, code] of [
        ["totp", authenticatorCode(operator.secret, 1)],
        ["recovery_code", again],
      ] as const) {
        const proved = await proveAgain(cookie, factor, code);
        expect(proved.status, factor).toBe(200);
        expect(proved.headers.get("cache-control")).toBe("no-store");
        // The session goes on under a new token: the one before opens nothing any more.
        const renewed = cookieSetBy(proved, SESSION);
        expect(renewed).not.toBe(cookie);
        expect(attributesOf(proved, SESSION)).toEqual(STRICT);
        expect(await refusalOf(await readSession({ Cookie: cookie }))).toMatchObject(
          SESSION_REQUIRED,
        );
        cookie = renewed;
        const shown = (await proved.json()) as Shown;
        // Fixed-width UTC instants: their order as text is their order in time.
        expect(shown.second_factor_proved_at > last.second_factor_proved_at).toBe(true);
        expect({ ...shown, second_factor_proved_at: "" }).toEqual({
          ...before,
          second_factor_proved_at: "",
        });
        expect(await shownWith(cookie)).toEqual(shown);
        last = shown;
      }
      expect(await refusalOf(await proveAgain(cookie, "recovery_code", again))).toMatchObject(
        INCORRECT,
      );
    },
    WITH_INVITATIONS,
  );

  it("CONF-OPS-017: refuses a proof without a session, or without the proof of its origin", async () => {
    const code = operator.recoveryCodes[2] ?? "";
    const pending = cookieSetBy(await givePassword(operator.email), PENDING);
    const token = pending.split("=")[1] ?? "";
    for (const cookie of [
      undefined,
      pending,
      `${SESSION}=${token}`,
      `${SESSION}=${"A".repeat(43)}`,
    ]) {
      const answer = await proveAgain(cookie, "recovery_code", code);
      expect(await refusalOf(answer)).toMatchObject(SESSION_REQUIRED);
    }

    const base = operatorProcess();
    const { "X-CSRF-Protection": _, ...origin } = proofFor(base);
    const answer = await call(base, "/api/operator/auth/step-up", {
      method: "POST",
      headers: origin,
    });
    expect(await refusalOf(answer)).toMatchObject({ status: 403, body: { code: "csrf_failed" } });
  });

  it(
    "CONF-OPS-018: refuses the sixth proof of an operator, who can still sign in",
    async () => {
      await startInFreshWindow(WINDOW_SECONDS);
      const [first = "", second = "", used = "", unused = "", signIn = ""] = limited.recoveryCodes;
      const opened = await openSession(limited, first);
      const other = await openSession(limited, second);

      const session = cookieSetBy(await proveAgain(opened, "recovery_code", used), SESSION);
      for (let attempt = 2; attempt <= LIMIT; attempt++) {
        const refused = await proveAgain(session, "recovery_code", WRONG_CODE);
        expect(await refusalOf(refused), `attempt ${attempt}`).toMatchObject(INCORRECT);
      }
      for (const cookie of [session, other]) {
        const refused = await proveAgain(cookie, "recovery_code", unused);
        expect(refused.headers.get("retry-after")).toMatch(/^[1-9][0-9]*$/);
        expect(refused.headers.get("cache-control")).toBe("no-store");
        expect(await refusalOf(refused)).toMatchObject({
          status: 429,
          cookies: [],
          body: { code: "too_many_requests" },
        });
        expect((await readSession({ Cookie: cookie })).status).toBe(200);
      }

      await openSession(limited, signIn);
    },
    WITH_INVITATIONS,
  );
});
