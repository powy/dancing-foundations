import {
  authPasswordReset,
  authSignInBearer,
  authSignOut,
  authSignUp,
  authSignUpComplete,
  organizationCreate,
} from "@app/api-client";
import { describe, expect, it } from "vitest";
import { newAddress, PHRASE, signUpAccount, tokenInMail } from "../src/account.js";
import { plainFetch } from "../src/http.js";
import { call, secondProcess } from "../src/instances.js";

// What a client that is not a browser sends (ADR-0107, contract point 6): the custom header, and
// neither an `Origin` nor a cookie. Node's `fetch` adds neither by itself. The same request with a
// cookie is refused: `CONF-SESSION-001`.
const headers = { "X-CSRF-Protection": "1" };
const SIGNED_OUT_PATHS = [
  "/api/auth/sign-up",
  "/api/auth/password-reset",
  "/api/auth/sign-in/bearer",
];

describe("a request with neither an Origin nor a cookie", () => {
  it("CONF-MOBILE-013: starts a sign-up, whose email arrives, and completes it", async () => {
    const email = newAddress();

    const asked = await authSignUp({ body: { email }, headers });
    expect(asked.response?.status).toBe(202);
    const token = await tokenInMail(email, "signUp");
    const completed = await authSignUpComplete({
      body: { token, password: PHRASE, terms_version: "1" },
      headers,
    });

    expect(completed.response?.status).toBe(201);
  });

  it("CONF-MOBILE-013: signs in for a token, acts with it, never without the custom header, and signs out", async () => {
    const { email, accountId } = await signUpAccount();

    const signedIn = await authSignInBearer({
      body: { email, password: PHRASE, client_name: "Pixel 9, Android 16" },
      headers,
    });
    expect(signedIn.response?.status).toBe(200);
    expect(signedIn.data?.account_id).toBe(accountId);
    const withToken = { ...headers, Authorization: `Bearer ${signedIn.data?.token}` };
    const created = await organizationCreate({ body: { name: "Acme" }, headers: withToken });
    expect(created.response?.status).toBe(201);
    for (const proof of [{}, { "X-CSRF-Protection": "0" }]) {
      const refused = await organizationCreate({
        body: { name: "Acme" },
        headers: { ...proof, Authorization: withToken.Authorization },
      });
      expect(refused.response?.status).toBe(403);
      expect((refused.error as { code?: string } | undefined)?.code).toBe("csrf_failed");
    }
    const signedOut = await authSignOut({ headers: withToken });
    expect(signedOut.response?.status).toBe(204);

    const after = await organizationCreate({ body: { name: "Acme" }, headers: withToken });
    expect(after.response?.status).toBe(401);
  });

  it("CONF-MOBILE-013: asks for a password reset, whose email arrives", async () => {
    const { email } = await signUpAccount();

    const asked = await authPasswordReset({ body: { email }, headers });

    expect(asked.response?.status).toBe(202);
    expect(await tokenInMail(email, "passwordReset")).toHaveLength(43);
  });

  it("CONF-MOBILE-013: passes too while bearer sessions are off", async () => {
    const asked = await call(secondProcess(), "/api/auth/sign-up", {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ email: newAddress() }),
    });

    expect(asked.status).toBe(202);
  });

  it("CONF-MOBILE-013: is refused without the custom header, or with another value", async () => {
    for (const path of SIGNED_OUT_PATHS) {
      for (const proof of [{}, { "X-CSRF-Protection": "0" }]) {
        const refused = await plainFetch(path, {
          method: "POST",
          headers: { ...proof, "Content-Type": "application/json" },
          body: "{}",
        });

        expect(refused.status, path).toBe(403);
        expect(((await refused.json()) as { code: string }).code, path).toBe("csrf_failed");
      }
    }
  });

  it("CONF-MOBILE-013: opens nothing to another origin, on a preflight or on an answer", async () => {
    const foreign = { Origin: "https://evil.example" };
    const path = "/api/auth/sign-up";
    const preflight = await plainFetch(path, {
      method: "OPTIONS",
      headers: {
        ...foreign,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-csrf-protection, content-type",
      },
    });
    const read = await plainFetch("/api/config", { headers: foreign });
    const change = await plainFetch(path, { method: "POST", headers: { ...headers, ...foreign } });

    for (const answer of [preflight, read, change]) {
      const names = [...answer.headers.keys()];
      expect(names.filter((name) => name.startsWith("access-control-"))).toEqual([]);
    }
    expect(change.status).toBe(403);
  });
});
