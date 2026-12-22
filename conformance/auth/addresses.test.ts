import { accountGet, authSignIn, authSignUp, authSignUpComplete } from "@app/api-client";
import { describe, expect, it } from "vitest";
import {
  mailsTo,
  PHRASE,
  proofHeaders,
  sessionCookieOf,
  tokenInMail,
  waitForMail,
} from "../src/account.js";
import { readContractFile } from "../src/contract.js";

// The normalized form of an address (`contract/stored-formats.md`), proved with the vectors of
// `contract/auth-vectors.json` that the package's own test reads too: what a client submits in one
// spelling, the application reads in the stored one, for the email it sends, the account it creates
// and the sign-in that follows.
type Vector = { submitted: string; normalized: string | null; sendable?: boolean };
const vectors = readContractFile<{ addresses: Vector[] }>("auth-vectors.json").addresses;

// A vector is made unique per case by a tag in front of its local part, which no step changes.
// The one that is as long as an address may be keeps its own form, which no tag would fit.
function tagged(vector: Vector, tag: string): { submitted: string; normalized: string } {
  const normalized = vector.normalized as string;
  if (normalized.length > 200) return { submitted: vector.submitted, normalized };
  return {
    submitted: vector.submitted.replace(/^(\s*)/u, `$1${tag}`),
    normalized: `${tag}${normalized}`,
  };
}

describe("the normalized form of an address", () => {
  it("CONF-AUTH-030: refuses what the vectors refuse, and an address the application cannot send to, naming the field", async () => {
    const refused = vectors.filter(
      (entry) => entry.normalized === null || entry.sendable === false,
    );
    expect(refused.length).toBeGreaterThan(0);
    for (const vector of refused) {
      const { response, error } = await authSignUp({
        body: { email: vector.submitted },
        headers: proofHeaders(),
      });

      expect(response?.status, JSON.stringify(vector.submitted)).toBe(422);
      const first = (error as { errors: { location: unknown[]; code: string }[] }).errors[0];
      expect(first?.location).toEqual(["body", "email"]);
      expect(first?.code).toBe("invalid_format");
    }
  });

  it("CONF-AUTH-030: sends the sign-up email to the normalized address and to no other", async () => {
    for (const vector of vectors.filter((entry) => entry.sendable === true)) {
      const tag = `v${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}-`;
      const { submitted, normalized } = tagged(vector, tag);

      const { response } = await authSignUp({
        body: { email: submitted },
        headers: proofHeaders(),
      });

      expect(response?.status, JSON.stringify(vector.submitted)).toBe(202);
      await waitForMail(normalized, 1);
      const [mail, ...others] = await mailsTo(normalized);
      if (normalized.length <= 200) expect(others).toEqual([]);
      expect(mail?.recipients, JSON.stringify(vector.submitted)).toEqual([normalized]);
    }
  });

  it("CONF-AUTH-030: stores the normalized address, and signs in with any spelling of it", async () => {
    const tag = `s${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}-`;
    const submitted = ` ${tag}Ada.Lovelace+News@Example.ORG　`;
    const normalized = `${tag}ada.lovelace+news@example.org`;
    await authSignUp({ body: { email: submitted }, headers: proofHeaders() });
    const token = await tokenInMail(normalized, "signUp");
    const completed = await authSignUpComplete({
      body: { token, password: PHRASE, terms_version: "1" },
      headers: proofHeaders(),
    });
    expect(completed.response?.status).toBe(201);

    const again = await authSignIn({
      body: { email: `${tag}ADA.LOVELACE+NEWS@example.org`, password: PHRASE },
      headers: proofHeaders(),
    });

    expect(again.response?.status).toBe(200);
    const cookie = sessionCookieOf(again.response) as string;
    const read = await accountGet({ headers: { Cookie: cookie } });
    expect(read.data?.email).toBe(normalized);
  });
});
