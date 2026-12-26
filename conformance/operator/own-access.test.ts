import { beforeAll, describe, expect, it } from "vitest";
import { PHRASE } from "../src/account.js";
import { call, operatorProcess, proofFor } from "../src/instances.js";
import {
  authenticatorCode,
  cookieSetBy,
  type EnrolledOperator,
  enrollOperator,
  giveCode,
  givePassword,
  openSession,
  PENDING,
  post,
  readSession,
  refusalOf,
  SESSION,
  WITH_INVITATIONS,
} from "../src/operators.js";
import { startInFreshWindow } from "../src/windows.js";

const WINDOW_SECONDS = 900;
const NEW_PHRASE = "another-long-passphrase-9";
const UNKNOWN_FACTOR = "018f0000-0000-7000-8000-000000000000";
const RECOVERY_CODE = /^([A-Z2-7]{4}-){5}[A-Z2-7]{4}$/;
const SESSION_REQUIRED = {
  status: 401,
  cookies: [],
  body: { code: "operator_session_required" },
};

type Factors = {
  factors: { id: string; type: string; created_at: string }[];
  recovery_codes_left: number;
};
type Sessions = { sessions: { id: string; is_current: boolean; second_factor: string }[] };

const request = (method: string, path: string, cookie?: string): Promise<Response> => {
  const base = operatorProcess();
  return call(base, `/api/operator/auth/${path}`, {
    method,
    headers: { ...proofFor(base), ...(cookie === undefined ? {} : { Cookie: cookie }) },
  });
};

async function shown<Answer>(path: string, cookie: string): Promise<Answer> {
  const answer = await request("GET", path, cookie);
  expect(answer.status).toBe(200);
  expect(answer.headers.get("cache-control")).toBe("no-store");
  return (await answer.json()) as Answer;
}

const expectDone = (answer: Response): void => {
  expect(answer.status).toBe(204);
  expect(answer.headers.get("cache-control")).toBe("no-store");
  expect(answer.headers.getSetCookie()).toEqual([]);
};

describe("an operator's own access", () => {
  // An enrollment takes seconds, so the cases share three operators, each under the five passwords
  // and the five codes of a window (CONF-OPS-013).
  let changing: EnrolledOperator;
  let adding: EnrolledOperator;
  let renewing: EnrolledOperator;

  beforeAll(async () => {
    [changing, adding, renewing] = await Promise.all([
      enrollOperator(),
      enrollOperator(),
      enrollOperator(),
    ]);
  }, WITH_INVITATIONS);

  it(
    "CONF-OPS-019: changes the password with the current one, and ends the other sessions",
    async () => {
      await startInFreshWindow(WINDOW_SECONDS);
      const [first = "", second = ""] = changing.recoveryCodes;
      const other = await openSession(changing, first);
      const session = await openSession(changing, second);
      const change = (current_password: string, password: string) =>
        post("password", { current_password, password }, session);

      expect(await refusalOf(await change(PHRASE, "short"))).toMatchObject({
        status: 422,
        body: { code: "validation_failed", errors: [{ location: ["body", "password"] }] },
      });
      expect(await refusalOf(await change(NEW_PHRASE, NEW_PHRASE))).toMatchObject({
        status: 403,
        cookies: [],
        body: { code: "incorrect_password" },
      });
      expect((await readSession({ Cookie: other })).status).toBe(200);

      expectDone(await change(PHRASE, NEW_PHRASE));

      expect((await readSession({ Cookie: session })).status).toBe(200);
      expect(await refusalOf(await readSession({ Cookie: other }))).toMatchObject(SESSION_REQUIRED);
      // The fifth attempt of the window: the changes are counted with the sign-ins.
      expect((await givePassword(changing.email, NEW_PHRASE)).status).toBe(204);
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-020: adds an authenticator, removes another, and never the last one",
    async () => {
      const session = await openSession(adding, adding.recoveryCodes[0] ?? "");
      const before = await shown<Factors>("factors", session);
      expect(before).toMatchObject({ factors: [{ type: "totp" }], recovery_codes_left: 9 });
      const [{ id: first } = { id: "" }] = before.factors;
      const last = await request("DELETE", `factors/${first}`, session);
      expect(await refusalOf(last)).toMatchObject({ status: 409, body: { code: "conflict" } });

      const asked = await post("factors/totp", undefined, session);
      expect(asked.status).toBe(200);
      expect(asked.headers.get("cache-control")).toBe("no-store");
      const { secret } = (await asked.json()) as { secret: string };
      expect(secret).not.toBe(adding.secret);
      expect(await shown<Factors>("factors", session)).toEqual(before);
      const wrong = await post("factors/totp/confirm", { code: "wrong" }, session);
      expect(await refusalOf(wrong)).toMatchObject({
        status: 403,
        cookies: [],
        body: { code: "incorrect_second_factor" },
      });
      expectDone(await post("factors/totp/confirm", { code: authenticatorCode(secret) }, session));

      const after = await shown<Factors>("factors", session);
      expect(after.factors.map(({ id }) => id)).toEqual([first, expect.any(String)]);
      expect(after.recovery_codes_left).toBe(9);
      const unknown = await request("DELETE", `factors/${UNKNOWN_FACTOR}`, session);
      expect(await refusalOf(unknown)).toMatchObject({ status: 404, body: { code: "not_found" } });
      expectDone(await request("DELETE", `factors/${first}`, session));

      // The authenticator removed signs nobody in; the one added does.
      const pending = cookieSetBy(await givePassword(adding.email), PENDING);
      const removed = await giveCode(pending, "totp", authenticatorCode(adding.secret, 1));
      expect(await refusalOf(removed)).toMatchObject({
        status: 403,
        body: { code: "incorrect_second_factor" },
      });
      const added = await giveCode(pending, "totp", authenticatorCode(secret, 1));
      cookieSetBy(added, SESSION);
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-022: shows the open sessions and ends the others",
    async () => {
      const [first = "", second = ""] = renewing.recoveryCodes;
      const other = await openSession(renewing, first);
      const session = await openSession(renewing, second);

      const { sessions } = await shown<Sessions>("sessions", session);
      expect(sessions).toMatchObject([
        { is_current: true, second_factor: "recovery_code" },
        { is_current: false, second_factor: "recovery_code" },
      ]);
      expectDone(await post("sessions/revoke-others", undefined, session));

      expect(await refusalOf(await readSession({ Cookie: other }))).toMatchObject(SESSION_REQUIRED);
      expect(await shown<Sessions>("sessions", session)).toEqual({ sessions: [sessions[0]] });
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-021: replaces the recovery codes, shown once",
    async () => {
      const [, , used = "", replaced = ""] = renewing.recoveryCodes;
      const session = await openSession(renewing, used);

      const answer = await post("recovery-codes", undefined, session);

      expect(answer.status).toBe(200);
      expect(answer.headers.get("cache-control")).toBe("no-store");
      const { recovery_codes: codes } = (await answer.json()) as { recovery_codes: string[] };
      expect(new Set(codes).size).toBe(10);
      for (const code of codes) expect(code).toMatch(RECOVERY_CODE);
      expect((await shown<Factors>("factors", session)).recovery_codes_left).toBe(10);
      const pending = cookieSetBy(await givePassword(renewing.email), PENDING);
      expect(await refusalOf(await giveCode(pending, "recovery_code", replaced))).toMatchObject({
        status: 403,
        body: { code: "incorrect_second_factor" },
      });
      cookieSetBy(await giveCode(pending, "recovery_code", codes[0] ?? ""), SESSION);
    },
    WITH_INVITATIONS,
  );

  it("CONF-OPS-023: takes a session, and the proof of its origin for a change", async () => {
    const pending = cookieSetBy(await givePassword(adding.email), PENDING);
    const body = { current_password: PHRASE, password: NEW_PHRASE };
    for (const cookie of [undefined, pending, `${SESSION}=${"A".repeat(43)}`]) {
      const answers = await Promise.all([
        request("GET", "factors", cookie),
        request("GET", "sessions", cookie),
        request("DELETE", `factors/${UNKNOWN_FACTOR}`, cookie),
        post("password", body, cookie),
        post("factors/totp", undefined, cookie),
        post("factors/totp/confirm", { code: "123456" }, cookie),
        post("recovery-codes", undefined, cookie),
        post("sessions/revoke-others", undefined, cookie),
      ]);
      for (const answer of answers) {
        expect(await refusalOf(answer)).toMatchObject(SESSION_REQUIRED);
      }
    }

    const base = operatorProcess();
    const { "X-CSRF-Protection": _, ...origin } = proofFor(base);
    for (const [method, path] of [
      ["POST", "password"],
      ["DELETE", `factors/${UNKNOWN_FACTOR}`],
      ["POST", "factors/totp"],
      ["POST", "factors/totp/confirm"],
      ["POST", "recovery-codes"],
      ["POST", "sessions/revoke-others"],
    ] as const) {
      const answer = await call(base, `/api/operator/auth/${path}`, { method, headers: origin });
      expect(await refusalOf(answer), path).toMatchObject({
        status: 403,
        body: { code: "csrf_failed" },
      });
    }
  });
});
