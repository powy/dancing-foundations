import { beforeAll, describe, expect, it } from "vitest";
import { newAddress, PHRASE, signUpAccount } from "../src/account.js";
import { call, operatorProcess, proofFor } from "../src/instances.js";
import {
  authenticatorCode,
  cookieSetBy,
  type EnrolledOperator,
  enrollOperator,
  inviteOperator,
  post,
  refusalOf,
} from "../src/operators.js";
import { applicationAddress } from "../src/wrapper.js";

const PENDING = "__Host-operator-sign-in";
const SESSION = "__Host-operator-session";
const UNKNOWN_TOKEN = "A".repeat(43);
// Each invitation starts the command line in a container, which takes seconds while the whole suite runs.
const WITH_INVITATIONS = 90_000;
const SESSION_REQUIRED = { status: 401, body: { code: "operator_session_required" } };

const givePassword = (email: string, password = PHRASE): Promise<Response> =>
  post("sign-in", { email, password });

const giveCode = (cookie: string | undefined, second_factor: string, code: string) =>
  post("sign-in/factor", { second_factor, code }, cookie);

const readSession = (headers: { [name: string]: string } = {}): Promise<Response> =>
  call(operatorProcess(), "/api/operator/auth/session", { headers });

/** The attributes of a cookie an answer sets, but its lifetime. */
function attributesOf(response: Response, name: string): string[] {
  const line = response.headers.getSetCookie().find((entry) => entry.startsWith(`${name}=`));
  const [, ...attributes] = (line ?? "").split("; ");
  return attributes.filter((attribute) => !attribute.startsWith("Max-Age=")).sort();
}

const STRICT = ["HttpOnly", "Path=/", "SameSite=Strict", "Secure"];

describe("the sign-in of an operator", () => {
  // One operator for every case: an enrollment takes seconds. A case that signs in uses a recovery
  // code of its own, since an authenticator code works once.
  let operator: EnrolledOperator;
  let unusedCodes: string[];

  const recoveryCode = (): string => {
    const code = unusedCodes.pop();
    if (code === undefined) throw new Error("no recovery code is left");
    return code;
  };

  async function openPending(): Promise<string> {
    return cookieSetBy(await givePassword(operator.email), PENDING);
  }

  async function openSession(): Promise<string> {
    const answer = await giveCode(await openPending(), "recovery_code", recoveryCode());
    return cookieSetBy(answer, SESSION);
  }

  beforeAll(async () => {
    operator = await enrollOperator();
    unusedCodes = [...operator.recoveryCodes];
  }, WITH_INVITATIONS);

  it("CONF-OPS-006: takes the password, then an authenticator code, and only then opens a session", async () => {
    const password = await givePassword(operator.email);
    const pending = cookieSetBy(password, PENDING);
    const halfWay = await readSession({ Cookie: pending });
    // The enrollment may have used the current step: the next one is within the clock's tolerance.
    const code = authenticatorCode(operator.secret, 1);
    const signedIn = await giveCode(pending, "totp", code);
    const session = cookieSetBy(signedIn, SESSION);
    const read = await readSession({ Cookie: session });

    expect(password.status).toBe(204);
    expect(password.headers.get("cache-control")).toBe("no-store");
    expect(password.headers.getSetCookie()).toHaveLength(1);
    expect(attributesOf(password, PENDING)).toEqual(STRICT);
    expect(await refusalOf(halfWay)).toMatchObject(SESSION_REQUIRED);

    expect(signedIn.status).toBe(200);
    expect(signedIn.headers.get("cache-control")).toBe("no-store");
    expect(attributesOf(signedIn, SESSION)).toEqual(STRICT);
    expect(signedIn.headers.getSetCookie()).toContainEqual(
      expect.stringMatching(new RegExp(`^${PENDING}=; Max-Age=0; `)),
    );
    const shown = (await signedIn.json()) as { [field: string]: string };
    expect(shown).toMatchObject({ email: operator.email, display_name: "Lea", role: "lead" });
    const lifetime = Date.parse(shown.expires_at ?? "") - Date.now();
    expect(lifetime).toBeGreaterThan(11.9 * 3600 * 1000);
    expect(lifetime).toBeLessThanOrEqual(12 * 3600 * 1000 + 5000);
    expect(read.status).toBe(200);
    expect(read.headers.get("cache-control")).toBe("no-store");
    expect(await read.json()).toEqual(shown);

    // Both the code and the pending sign-in are used up.
    expect(await refusalOf(await giveCode(pending, "recovery_code", recoveryCode()))).toMatchObject(
      SESSION_REQUIRED,
    );
    const again = await giveCode(await openPending(), "totp", code);
    expect(await refusalOf(again)).toMatchObject({
      status: 403,
      body: { code: "incorrect_second_factor" },
    });
  });

  it(
    "CONF-OPS-007: gives one refusal to a wrong password, an unknown address, an account and an operator not enrolled",
    async () => {
      const account = await signUpAccount();
      const invited = await inviteOperator();
      const { token, enrollmentCode } = invited;
      const accepted = await post("invitations/accept", {
        token,
        enrollment_code: enrollmentCode,
        password: PHRASE,
      });
      expect(accepted.status).toBe(204);

      const refusals = [];
      for (const [email, password] of [
        [operator.email, "another-long-passphrase-8"],
        [operator.email, ""],
        [newAddress(), PHRASE],
        ["not an address", PHRASE],
        ["le\u0000a@example.org", PHRASE],
        [account.email, account.password],
        [invited.email, PHRASE],
      ] as const) {
        refusals.push(await refusalOf(await givePassword(email, password)));
      }

      expect(refusals[0]).toMatchObject({
        status: 401,
        cookies: [],
        body: { code: "unauthenticated" },
      });
      for (const refusal of refusals) expect(refusal).toEqual(refusals[0]);
    },
    WITH_INVITATIONS,
  );

  it("CONF-OPS-008: accepts a recovery code once, and lets a wrong code be corrected", async () => {
    const pending = await openPending();
    const code = recoveryCode();
    const incorrect = { status: 403, cookies: [], body: { code: "incorrect_second_factor" } };

    for (const [factor, wrong] of [
      ["recovery_code", "AAAA-AAAA-AAAA-AAAA-AAAA-AAAA"],
      ["recovery_code", ""],
      ["totp", ""],
      // A code of the other kind is a wrong one.
      ["totp", code],
      ["recovery_code", authenticatorCode(operator.secret, 1)],
    ] as const) {
      expect(await refusalOf(await giveCode(pending, factor, wrong))).toMatchObject(incorrect);
    }
    const right = await giveCode(pending, "recovery_code", code.toLowerCase().replaceAll("-", ""));
    expect(right.status).toBe(200);

    const again = await giveCode(await openPending(), "recovery_code", code);
    expect(await refusalOf(again)).toMatchObject(incorrect);
  });

  it("CONF-OPS-009: refuses the second factor without a pending sign-in", async () => {
    for (const cookie of [undefined, `${PENDING}=${UNKNOWN_TOKEN}`, `${PENDING}=x`]) {
      const refused = await giveCode(cookie, "recovery_code", "AAAA-AAAA-AAAA-AAAA-AAAA-AAAA");
      expect(await refusalOf(refused)).toMatchObject({ ...SESSION_REQUIRED, cookies: [] });
    }
  });

  it("CONF-OPS-010: keeps the sessions of accounts and of operators apart, and takes no bearer token", async () => {
    const account = await signUpAccount();
    const accountToken = account.cookie.split("=")[1] ?? "";
    const session = await openSession();
    const token = session.split("=")[1] ?? "";

    for (const headers of [
      { Cookie: account.cookie },
      { Cookie: `${SESSION}=${accountToken}` },
      { Authorization: `Bearer ${token}` },
      { Authorization: `Bearer ${accountToken}` },
    ]) {
      expect(await refusalOf(await readSession(headers))).toMatchObject(SESSION_REQUIRED);
    }
    const both = await readSession({ Cookie: session, Authorization: `Bearer ${token}` });
    expect(await refusalOf(both)).toMatchObject({ status: 400, body: { code: "bad_request" } });

    for (const Cookie of [session, `__Host-session=${token}`]) {
      const refused = await call(applicationAddress(), "/api/account", { headers: { Cookie } });
      expect(await refusalOf(refused)).toMatchObject({
        status: 401,
        body: { code: "unauthenticated" },
      });
    }
    expect((await readSession({ Cookie: session })).status).toBe(200);
  });

  it("CONF-OPS-011: ends the session on the server at sign-out, and answers the same without one", async () => {
    const session = await openSession();

    for (const cookie of [session, session, undefined, `${SESSION}=x`]) {
      const answer = await post("sign-out", undefined, cookie);
      expect(answer.status).toBe(204);
      expect(answer.headers.get("cache-control")).toBe("no-store");
      expect(answer.headers.getSetCookie()).toEqual([
        expect.stringMatching(new RegExp(`^${SESSION}=; Max-Age=0; `)),
      ]);
      expect(await refusalOf(await readSession({ Cookie: session }))).toMatchObject(
        SESSION_REQUIRED,
      );
    }
  });

  it("CONF-OPS-012: refuses a request that changes the sign-in without the proof of its origin", async () => {
    const base = operatorProcess();
    for (const path of ["sign-in", "sign-in/factor", "sign-out"]) {
      const { "X-CSRF-Protection": _, ...origin } = proofFor(base);
      const refused = await call(base, `/api/operator/auth/${path}`, {
        method: "POST",
        headers: origin,
      });
      expect(await refusalOf(refused), path).toMatchObject({
        status: 403,
        body: { code: "csrf_failed" },
      });
    }
  });
});
