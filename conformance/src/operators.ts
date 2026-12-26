// What a case needs to hold an operator: one invited with the command every backend has
// (`contract/commands.md`), run in the backoffice's container since no route creates the first one, and
// an authenticator application. The process is a production one, which refuses the fixed secret of
// the tests: the codes come from the secret an enrollment shows, computed here.
import { createHmac } from "node:crypto";
import { mailCount, newAddress, PHRASE, tokenInMail, waitForMail } from "./account.js";
import { containerOf, outputOf } from "./containers.js";
import { call, operatorProcess, proofFor } from "./instances.js";

const BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const STEP_SECONDS = 30;

export type OperatorInvitation = { email: string; token: string; enrollmentCode: string };

/** Invite an operator, and read the two secrets where each one goes: the command's answer and the email. */
export async function inviteOperator(): Promise<OperatorInvitation> {
  const email = newAddress();
  const enrollmentCode = await enrollmentCodeFrom(
    "create",
    email,
    "--name",
    "Lea",
    "--role",
    "lead",
  );
  return { email, token: await tokenInMail(email, "invitation"), enrollmentCode };
}

/** Reset an operator's access, and read the two secrets of the new invitation. */
export async function resetAccess(email: string): Promise<OperatorInvitation> {
  const received = await mailCount(email);
  const enrollmentCode = await enrollmentCodeFrom("reset", email);
  await waitForMail(email, received + 1);
  // The catcher answers the latest email first.
  return { email, token: await tokenInMail(email, "invitation"), enrollmentCode };
}

/** Run a command that starts an invitation, and read the code it prints. */
async function enrollmentCodeFrom(
  command: "create" | "reset",
  email: string,
  ...options: string[]
): Promise<string> {
  const printed = await outputOf(await containerOf("api-operator"), [
    ...["python", "-m", "app.operations", "--json", "operators", command, "--email", email],
    ...options,
    ...["--operator", "suite", "--reason", "a conformance case", "--yes"],
  ]);
  return (JSON.parse(printed) as { enrollment_code: string }).enrollment_code;
}

/** A request to the operators' API that changes state, with a cookie when there is one. */
export async function post(path: string, body?: unknown, cookie?: string): Promise<Response> {
  const base = operatorProcess();
  return call(base, `/api/operator/auth/${path}`, {
    method: "POST",
    headers: {
      ...proofFor(base),
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(cookie === undefined ? {} : { Cookie: cookie }),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
}

export const PENDING = "__Host-operator-sign-in";
export const SESSION = "__Host-operator-session";
// Each invitation starts the command line in a container, which takes seconds while the whole suite runs.
export const WITH_INVITATIONS = 90_000;

export const givePassword = (email: string, password = PHRASE): Promise<Response> =>
  post("sign-in", { email, password });

export const giveCode = (cookie: string | undefined, second_factor: string, code: string) =>
  post("sign-in/factor", { second_factor, code }, cookie);

/** Sign in to a session of its own, with one of the recovery codes; its cookie. */
export async function openSession(
  { email }: EnrolledOperator,
  recoveryCode: string,
): Promise<string> {
  const pending = cookieSetBy(await givePassword(email), PENDING);
  return cookieSetBy(await giveCode(pending, "recovery_code", recoveryCode), SESSION);
}

export const readSession = (headers: { [name: string]: string } = {}): Promise<Response> =>
  call(operatorProcess(), "/api/operator/auth/session", { headers });

/** The `name=value` pair of a cookie an answer sets, or an error that says what came instead. */
export function cookieSetBy(response: Response, name: string): string {
  const pair = response.headers
    .getSetCookie()
    .map((line) => line.split(";")[0] ?? "")
    .find((candidate) => new RegExp(`^${name}=[A-Za-z0-9_-]{43}$`).test(candidate));
  if (pair === undefined) throw new Error(`${response.status} and no cookie ${name}`);
  return pair;
}

export const STRICT = ["HttpOnly", "Path=/", "SameSite=Strict", "Secure"];

/** The attributes of a cookie an answer sets, but its lifetime: `STRICT` for the operators' (ADR-0114). */
export function attributesOf(response: Response, name: string): string[] {
  const line = response.headers.getSetCookie().find((entry) => entry.startsWith(`${name}=`));
  const [, ...attributes] = (line ?? "").split("; ");
  return attributes.filter((attribute) => !attribute.startsWith("Max-Age=")).sort();
}

/** Everything of a refusal a person could tell two apart by, but the identifier of the request. */
export async function refusalOf(response: Response): Promise<unknown> {
  const { request_id: _, ...body } = (await response.json()) as { request_id: string };
  return { status: response.status, cookies: response.headers.getSetCookie(), body };
}

export type EnrolledOperator = { email: string; secret: string; recoveryCodes: string[] };

/** An active operator, whose password is `PHRASE`: invited, then enrolled as a person does. */
export async function enrollOperator(): Promise<EnrolledOperator> {
  return acceptAndEnroll(await inviteOperator());
}

/** Accept an invitation with the password `PHRASE`, and enroll an authenticator. */
export async function acceptAndEnroll({
  email,
  token,
  enrollmentCode,
}: OperatorInvitation): Promise<EnrolledOperator> {
  const invitation = { token, enrollment_code: enrollmentCode, password: PHRASE };
  const accepted = await post("invitations/accept", invitation);
  const cookie = cookieSetBy(accepted, "__Host-operator-enrollment");
  const shown = await post("factors/totp", undefined, cookie);
  const { secret } = (await shown.json()) as { secret: string };
  // It uses the current step up: a sign-in with an authenticator code then takes the next one.
  const code = authenticatorCode(secret);
  const confirmed = await post("factors/totp/confirm", { code }, cookie);
  if (confirmed.status !== 200) throw new Error(`the enrollment answered ${confirmed.status}`);
  const { recovery_codes: recoveryCodes } = (await confirmed.json()) as {
    recovery_codes: string[];
  };
  return { email, secret, recoveryCodes };
}

/** The code of a base32 secret `steps` steps from now, as an authenticator application shows it (RFC 6238). */
export function authenticatorCode(secret: string, steps = 0): string {
  const bits = [...secret].map((letter) => BASE32.indexOf(letter).toString(2).padStart(5, "0"));
  const key = Buffer.from((bits.join("").match(/.{8}/g) ?? []).map((byte) => parseInt(byte, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 1000 / STEP_SECONDS) + steps));
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = digest.readUInt8(digest.length - 1) & 0xf;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}
