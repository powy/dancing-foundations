import { authPasswordReset, authPasswordResetComplete } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { applicationAddress } from "../src/wrapper.js";

// The two routes of the password reset (C02). A valid link is in an email, and this stack has no
// mail server yet: what is proved here is what a client sees without one.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

function newAddress(): string {
  return `person-${crypto.randomUUID()}@example.org`;
}

type Entry = { location: unknown[]; code: string; params: Record<string, unknown> };

function entriesOf(error: unknown): Entry[] {
  return (error as { errors: Entry[] }).errors;
}

describe("POST /api/auth/password-reset", () => {
  it("CONF-AUTH-007: answers 202 with no body and no-store, whatever the address", async () => {
    for (const email of [newAddress(), `  ${newAddress().toUpperCase()}  `]) {
      const { response, error } = await authPasswordReset({ body: { email }, headers: proof });

      expect(response?.status).toBe(202);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(await response?.clone().text()).toBe("");
      expect(error).toBeUndefined();
    }
  });

  it("CONF-AUTH-007: refuses what is not an address, naming the field", async () => {
    for (const email of ["no-at-sign", "two@@ats.org", "@nolocal.org", "nodomain@"]) {
      const { response, error } = await authPasswordReset({ body: { email }, headers: proof });

      expect(response?.status, email).toBe(422);
      expect(entriesOf(error)).toEqual([
        { location: ["body", "email"], code: "invalid_format", params: {} },
      ]);
    }
  });

  it("CONF-AUTH-007: refuses a language the application does not offer", async () => {
    // `contract/conformance.env` offers `en` and `fr`.
    const { response, error } = await authPasswordReset({
      body: { email: newAddress(), language: "de" },
      headers: proof,
    });

    expect(response?.status).toBe(422);
    expect(entriesOf(error)).toEqual([
      { location: ["body", "language"], code: "invalid_choice", params: {} },
    ]);
  });
});

describe("POST /api/auth/password-reset/complete", () => {
  const token = "A".repeat(43);
  const passphrase = "a long passphrase for the suite";
  const tooShort = "short";
  const tooCommon = "Password1234";
  const good = { token, password: passphrase };

  it("CONF-AUTH-008: a link that is unknown or not a token is refused alike", async () => {
    const answers = [];
    for (const link of [token, "not a token", "B".repeat(43)]) {
      const { response, error } = await authPasswordResetComplete({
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

  it("CONF-AUTH-008: lists the faults of the password, before the link is read", async () => {
    const short = await authPasswordResetComplete({
      body: { ...good, password: tooShort },
      headers: proof,
    });
    const common = await authPasswordResetComplete({
      body: { ...good, password: tooCommon },
      headers: proof,
    });
    const long = await authPasswordResetComplete({
      body: { ...good, password: "x".repeat(1025) },
      headers: proof,
    });

    for (const answer of [short, common, long]) {
      expect(answer.response?.status).toBe(422);
    }
    expect(entriesOf(short.error)).toEqual([
      { location: ["body", "password"], code: "string_too_short", params: { min_length: 12 } },
    ]);
    expect(entriesOf(common.error).map((entry) => entry.code)).toEqual(["password_too_common"]);
    expect(entriesOf(long.error)).toEqual([
      { location: ["body", "password"], code: "string_too_long", params: { max_length: 1024 } },
    ]);
  });
});
