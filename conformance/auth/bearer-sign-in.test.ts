import { accountGet, authSignIn, authSignInBearer } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { newAddress, PHRASE, proofHeaders, signUpAccount } from "../src/account.js";
import { plainFetch } from "../src/http.js";
import { call, proofFor, secondProcess } from "../src/instances.js";

// The bearer sign-in (ADR-0107): the route a client that is not a browser signs in with. The stack
// turns it on (`contract/conformance.env`) and off again on the second process, since it is off by
// default. The pair limit of a sign-in is 3.
const PAIR_LIMIT = 3;
const CLIENT_NAME = "Pixel 9, Android 16";
const PATH = "/api/auth/sign-in/bearer";

function bearerSignIn(email: string, password = PHRASE, headers: Record<string, string> = {}) {
  return authSignInBearer({
    body: { email, password, client_name: CLIENT_NAME },
    headers: { ...proofHeaders(), ...headers },
  });
}

/** A body the generated client would not send. */
function send(body: object): Promise<Response> {
  return plainFetch(PATH, {
    method: "POST",
    headers: { ...proofHeaders(), "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

describe("POST /api/auth/sign-in/bearer", () => {
  it("CONF-MOBILE-001: answers 404 while bearer sessions are off, whatever the body", async () => {
    const base = secondProcess();
    const bodies = [
      { email: newAddress(), password: PHRASE, client_name: CLIENT_NAME },
      { unknown: true },
    ];

    for (const body of bodies) {
      const response = await call(base, PATH, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...proofFor(base) },
        body: JSON.stringify(body),
      });

      expect(response.status).toBe(404);
      expect((await response.json()).code).toBe("not_found");
      expect(response.headers.get("set-cookie")).toBeNull();
    }
  });

  it("CONF-MOBILE-002: answers the token, its expiry and the account, and sets no cookie", async () => {
    const account = await signUpAccount();

    const first = await bearerSignIn(`  ${account.email.toUpperCase()} `);
    const second = await bearerSignIn(account.email);

    for (const { response, data } of [first, second]) {
      expect(response?.status).toBe(200);
      expect(response?.headers.get("set-cookie")).toBeNull();
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect(data?.token).toMatch(/^[A-Za-z0-9_-]{43}$/);
      expect(Date.parse(data?.expires_at ?? "")).toBeGreaterThan(Date.now());
      expect(data?.account_id).toBe(account.accountId);
      expect(data?.email).toBe(account.email);
    }
    expect(second.data?.token).not.toBe(first.data?.token);
  });

  it("CONF-MOBILE-002: keeps the session of a cookie the request carried", async () => {
    const account = await signUpAccount();

    const { response } = await bearerSignIn(account.email, PHRASE, { Cookie: account.cookie });
    const read = await accountGet({ headers: { Cookie: account.cookie } });

    expect(response?.status).toBe(200);
    expect(read.response?.status).toBe(200);
  });

  it("CONF-MOBILE-003: refuses an unknown address, a non-address and a wrong password alike", async () => {
    const account = await signUpAccount();
    const refusals = [
      await bearerSignIn(newAddress()),
      await bearerSignIn("not an address"),
      await bearerSignIn(account.email, "not the passphrase at all"),
    ];

    const answers = refusals.map(({ response, error }) => {
      expect(response?.status).toBe(401);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      return { ...(error as object), request_id: undefined };
    });
    expect(answers[1]).toEqual(answers[0]);
    expect(answers[2]).toEqual(answers[0]);
    expect(answers[0]).toMatchObject({ code: "unauthenticated" });
  });

  it("CONF-MOBILE-003: refuses an unknown field, such as a device identifier, and a password too long", async () => {
    const valid = { email: newAddress(), password: PHRASE, client_name: CLIENT_NAME };

    for (const body of [
      { ...valid, device_id: "an-identifier" },
      { ...valid, password: "x".repeat(1025) },
    ]) {
      const response = await send(body);

      expect(response.status).toBe(422);
      expect((await response.json()).code).toBe("validation_failed");
    }
  });

  it("CONF-MOBILE-003: counts its attempts together with those of the cookie route", async () => {
    const email = newAddress();
    const body = { email, password: PHRASE };
    for (let attempt = 0; attempt < PAIR_LIMIT; attempt++) {
      const { response } =
        attempt % 2 === 0
          ? await bearerSignIn(email)
          : await authSignIn({ body, headers: proofHeaders() });
      expect(response?.status, `attempt ${attempt + 1}`).toBe(401);
    }

    const limited = [
      await bearerSignIn(email),
      await authSignIn({ body, headers: proofHeaders() }),
    ];

    for (const { response, error } of limited) {
      expect(response?.status).toBe(429);
      expect(error).toMatchObject({ code: "too_many_requests" });
      expect(response?.headers.get("retry-after")).toMatch(/^[1-9][0-9]*$/);
    }
  });

  it("CONF-MOBILE-004: requires a client name of 1 to 100 characters with no control character", async () => {
    const named = (clientName: string | undefined) =>
      send({ email: newAddress(), password: PHRASE, client_name: clientName });
    const controls = ["Pixel\n9", "Pixel\u00009", "Pixel\u007f9"];

    for (const refused of [undefined, "", "   ", "x".repeat(101), ...controls]) {
      const response = await named(refused);

      expect(response.status, JSON.stringify(refused)).toBe(422);
      const problem = await response.json();
      expect(problem.code).toBe("validation_failed");
      expect(problem.errors).toHaveLength(1);
      expect(problem.errors[0].location).toEqual(["body", "client_name"]);
    }
    // Accepted: the attempt goes on to the password, which is refused for an unknown address.
    expect((await named("x".repeat(100))).status).toBe(401);
  });
});
