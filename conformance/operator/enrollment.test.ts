import { describe, expect, it } from "vitest";
import { PHRASE } from "../src/account.js";
import { operatorApiDocument } from "../src/contract.js";
import { call, proofFor } from "../src/instances.js";
import {
  authenticatorCode,
  inviteOperator,
  type OperatorInvitation,
  post,
} from "../src/operators.js";
import { applicationAddress } from "../src/wrapper.js";

const ACCEPT = "invitations/accept";
const AUTHENTICATOR = "factors/totp";
const CONFIRM = "factors/totp/confirm";
const COOKIE = "__Host-operator-enrollment";
const UNKNOWN_TOKEN = "A".repeat(43);
const UNKNOWN_CODE = "AAAA-AAAA-AAAA-AAAA-AAAA-AAAA";
// Each invitation starts the command line in a container, which takes seconds while the whole suite runs.
const WITH_INVITATIONS = 90_000;
const RECOVERY_CODE = /^([A-Z2-7]{4}-){5}[A-Z2-7]{4}$/;

type Authenticator = { secret: string; uri: string };
type Secrets = Pick<OperatorInvitation, "token" | "enrollmentCode">;

const accept = ({ token, enrollmentCode }: Secrets, password = PHRASE): Promise<Response> =>
  post(ACCEPT, { token, enrollment_code: enrollmentCode, password });

/** Everything of a refusal a person could tell two apart by, but the identifier of the request. */
async function refusalOf(response: Response): Promise<unknown> {
  const { request_id: _, ...body } = (await response.json()) as { request_id: string };
  return { status: response.status, cookies: response.headers.getSetCookie(), body };
}

const REFUSED = { status: 400, cookies: [], body: { code: "invalid_invitation" } };

async function openEnrollment(): Promise<string> {
  const response = await accept(await inviteOperator());
  const cookie = response.headers.getSetCookie()[0]?.split(";")[0];
  if (response.status !== 204 || cookie === undefined) throw new Error(`${response.status}`);
  return cookie;
}

const codeOf = async (response: Response): Promise<string> =>
  ((await response.json()) as { code: string }).code;

describe("the enrollment of an invited operator", () => {
  it(
    "CONF-OPS-001: takes the link and the enrollment code together, and one refusal for all the rest",
    async () => {
      const invitation = await inviteOperator();
      const { token, enrollmentCode } = invitation;
      const other = await inviteOperator();

      const refusals = [];
      for (const secrets of [
        { token, enrollmentCode: UNKNOWN_CODE },
        { token, enrollmentCode: "" },
        { token, enrollmentCode: other.enrollmentCode },
        { token: other.token, enrollmentCode },
        { token: UNKNOWN_TOKEN, enrollmentCode },
        { token: "", enrollmentCode },
        { token: UNKNOWN_TOKEN, enrollmentCode: UNKNOWN_CODE },
      ]) {
        refusals.push(await refusalOf(await accept(secrets)));
      }
      const accepted = await accept(invitation);

      expect(refusals[0]).toMatchObject(REFUSED);
      for (const refusal of refusals) expect(refusal).toEqual(refusals[0]);
      expect(accepted.status).toBe(204);
      expect(accepted.headers.get("cache-control")).toBe("no-store");
      const [cookie, ...others] = accepted.headers.getSetCookie();
      expect(others).toEqual([]);
      const [pair, ...attributes] = (cookie ?? "").split("; ");
      expect(pair).toMatch(new RegExp(`^${COOKIE}=[A-Za-z0-9_-]{43}$`));
      expect(attributes.filter((attribute) => !attribute.startsWith("Max-Age=")).sort()).toEqual([
        "HttpOnly",
        "Path=/",
        "SameSite=Strict",
        "Secure",
      ]);
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-002: uses both secrets up, each of them for any invitation",
    async () => {
      const [used, other] = [await inviteOperator(), await inviteOperator()];
      expect((await accept(used)).status).toBe(204);

      for (const secrets of [
        used,
        { token: used.token, enrollmentCode: other.enrollmentCode },
        { token: other.token, enrollmentCode: used.enrollmentCode },
      ]) {
        expect(await refusalOf(await accept(secrets))).toMatchObject(REFUSED);
      }
      expect((await accept(other)).status).toBe(204);
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-003: enrolls the authenticator, shows ten recovery codes once and ends",
    async () => {
      const cookie = await openEnrollment();

      const first = (await (await post(AUTHENTICATOR, undefined, cookie)).json()) as Authenticator;
      const shown = await post(AUTHENTICATOR, undefined, cookie);
      const { secret, uri } = (await shown.json()) as Authenticator;
      const nearby = [-1, 0, 1, 2].map((steps) => authenticatorCode(secret, steps));
      const wrongCode = ["000000", "111111", "222222", "333333", "444444"].find(
        (code) => !nearby.includes(code),
      );
      // A code of the replaced secret that is not, by chance, one of the new secret too.
      const replacedCode = [0, -1, 1]
        .map((steps) => authenticatorCode(first.secret, steps))
        .find((code) => !nearby.includes(code));
      const replaced = await post(CONFIRM, { code: replacedCode }, cookie);
      const wrong = await post(CONFIRM, { code: wrongCode }, cookie);
      const right = await post(CONFIRM, { code: authenticatorCode(secret) }, cookie);

      expect(shown.status).toBe(200);
      expect(shown.headers.get("cache-control")).toBe("no-store");
      expect(secret).toMatch(/^[A-Z2-7]{32}$/);
      expect(uri).toMatch(/^otpauth:\/\/totp\//);
      expect(new URL(uri).searchParams.get("secret")).toBe(secret);
      expect(first.secret).not.toBe(secret);
      for (const refused of [replaced, wrong]) {
        expect([refused.status, await codeOf(refused)]).toEqual([403, "incorrect_second_factor"]);
      }
      expect(right.status).toBe(200);
      expect(right.headers.get("cache-control")).toBe("no-store");
      const { recovery_codes: codes } = (await right.json()) as { recovery_codes: string[] };
      expect(new Set(codes).size).toBe(10);
      for (const code of codes) expect(code).toMatch(RECOVERY_CODE);
      expect(right.headers.getSetCookie()[0]).toMatch(new RegExp(`^${COOKIE}=; Max-Age=0; `));

      for (const after of [
        await post(CONFIRM, { code: authenticatorCode(secret, 1) }, cookie),
        await post(AUTHENTICATOR, undefined, cookie),
      ]) {
        expect([after.status, await codeOf(after)]).toEqual([401, "operator_session_required"]);
      }
    },
    WITH_INVITATIONS,
  );

  it(
    "CONF-OPS-004: needs an enrollment for the authenticator, and a password the policy accepts",
    async () => {
      for (const cookie of [undefined, `${COOKIE}=${UNKNOWN_TOKEN}`]) {
        for (const answer of [
          await post(AUTHENTICATOR, undefined, cookie),
          await post(CONFIRM, { code: "000000" }, cookie),
        ]) {
          expect([answer.status, await codeOf(answer)]).toEqual([401, "operator_session_required"]);
        }
      }

      const invitation = await inviteOperator();
      const weak = await accept(invitation, "short");
      expect(weak.status).toBe(422);
      expect(await weak.json()).toMatchObject({ errors: [{ location: ["body", "password"] }] });
      expect((await accept(invitation)).status).toBe(204);
    },
    WITH_INVITATIONS,
  );

  it("CONF-OPS-005: is not served at the public address", async () => {
    const base = applicationAddress();
    const paths = Object.keys(operatorApiDocument.paths);

    expect(paths).not.toEqual([]);
    for (const path of paths) {
      const answer = await call(base, path, { method: "POST", headers: proofFor(base) });
      expect(answer.status, path).toBe(404);
    }
  });
});
