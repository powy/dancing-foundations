// What a case needs to hold an operator: one invited with the command every backend has
// (`contract/commands.md`), run in the backoffice's container since no route creates the first one, and
// an authenticator application. The process is a production one, which refuses the fixed secret of
// the tests: the codes come from the secret an enrollment shows, computed here.
import { createHmac } from "node:crypto";
import { newAddress, tokenInMail } from "./account.js";
import { containerOf, outputOf } from "./containers.js";
import { call, operatorProcess, proofFor } from "./instances.js";

const BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const STEP_SECONDS = 30;

export type OperatorInvitation = { email: string; token: string; enrollmentCode: string };

/** Invite an operator, and read the two secrets where each one goes: the command's answer and the email. */
export async function inviteOperator(): Promise<OperatorInvitation> {
  const email = newAddress();
  const options = { "--email": email, "--name": "Lea", "--role": "lead", "--operator": "suite" };
  const printed = await outputOf(await containerOf("api-operator"), [
    ...["python", "-m", "app.operations", "--json", "operators", "create"],
    ...Object.entries(options).flat(),
    ...["--reason", "a conformance case", "--yes"],
  ]);
  const { enrollment_code: enrollmentCode } = JSON.parse(printed) as { enrollment_code: string };
  return { email, token: await tokenInMail(email, "invitation"), enrollmentCode };
}

/** A request to the operators' API, with the enrollment's cookie when there is one. */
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
