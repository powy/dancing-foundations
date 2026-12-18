import { authSignUp, authSignUpComplete } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { applicationAddress } from "../src/wrapper.js";

// The two routes of sign-up (C02, C09), as a client sees them without a valid link. What a link
// does, and the signed-in cases, are in `session-security.test.ts`, which reads the mail.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

function newAddress(): string {
  return `person-${crypto.randomUUID()}@example.org`;
}

type Entry = { location: unknown[]; code: string; params: Record<string, unknown> };

function entriesOf(error: unknown): Entry[] {
  return (error as { errors: Entry[] }).errors;
}

describe("POST /api/auth/sign-up", () => {
  it("CONF-AUTH-001: answers 202 with no body and no-store, whatever the address", async () => {
    for (const email of [newAddress(), `  ${newAddress().toUpperCase()}  `]) {
      const { response, error } = await authSignUp({ body: { email }, headers: proof });

      expect(response?.status).toBe(202);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(await response?.clone().text()).toBe("");
      expect(error).toBeUndefined();
    }
  });

  it("CONF-AUTH-001: refuses what is not an address, naming the field", async () => {
    for (const email of ["no-at-sign", "two@@ats.org", "@nolocal.org", "nodomain@"]) {
      const { response, error } = await authSignUp({ body: { email }, headers: proof });

      expect(response?.status, email).toBe(422);
      expect(entriesOf(error)).toEqual([
        { location: ["body", "email"], code: "invalid_format", params: {} },
      ]);
    }
  });

  it("CONF-AUTH-001: refuses a language the application does not offer", async () => {
    // `contract/conformance.env` offers `en` and `fr`.
    const { response, error } = await authSignUp({
      body: { email: newAddress(), language: "de" },
      headers: proof,
    });

    expect(response?.status).toBe(422);
    expect(entriesOf(error)).toEqual([
      { location: ["body", "language"], code: "invalid_choice", params: {} },
    ]);
  });
});

describe("POST /api/auth/sign-up/complete", () => {
  const token = "A".repeat(43);
  const passphrase = "a long passphrase for the suite";
  const tooShort = "short";
  const tooCommon = "Password1234";
  const good = { token, password: passphrase, terms_version: "1" };

  it("CONF-AUTH-002: a link that is unknown or not a token is refused alike", async () => {
    const answers = [];
    for (const link of [token, "not a token", "B".repeat(43)]) {
      const { response, error } = await authSignUpComplete({
        body: { ...good, token: link },
        headers: proof,
      });

      expect(response?.status).toBe(400);
      answers.push({ ...(error as object), request_id: undefined });
    }
    expect(answers[0]).toEqual(answers[1]);
    expect(answers[0]).toEqual(answers[2]);
    expect((answers[0] as unknown as { code: string }).code).toBe("invalid_link");
  });

  it("CONF-AUTH-003: lists the faults of the password and of the terms, before the link is read", async () => {
    const short = await authSignUpComplete({
      body: { ...good, password: tooShort },
      headers: proof,
    });
    const common = await authSignUpComplete({
      body: { ...good, password: tooCommon },
      headers: proof,
    });
    const long = await authSignUpComplete({
      body: { ...good, password: "x".repeat(1025) },
      headers: proof,
    });
    const terms = await authSignUpComplete({
      body: { ...good, terms_version: "0" },
      headers: proof,
    });

    for (const answer of [short, common, long, terms]) {
      expect(answer.response?.status).toBe(422);
    }
    expect(entriesOf(short.error)).toEqual([
      { location: ["body", "password"], code: "string_too_short", params: { min_length: 12 } },
    ]);
    expect(entriesOf(common.error).map((entry) => entry.code)).toEqual(["password_too_common"]);
    expect(entriesOf(long.error)).toEqual([
      { location: ["body", "password"], code: "string_too_long", params: { max_length: 1024 } },
    ]);
    expect(entriesOf(terms.error)).toEqual([
      { location: ["body", "terms_version"], code: "invalid_choice", params: {} },
    ]);
  });

  it("CONF-AUTH-003: lists the faults together", async () => {
    const { error } = await authSignUpComplete({
      body: { ...good, password: tooShort, terms_version: "0" },
      headers: proof,
    });

    expect(
      entriesOf(error)
        .map((entry) => entry.location[1])
        .sort(),
    ).toEqual(["password", "terms_version"]);
  });
});
