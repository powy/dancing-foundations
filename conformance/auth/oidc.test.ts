import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// Sign-in through an external identity provider is off unless configured (ADR-0017). The
// application's own process is given none, so what is proved here is what a client sees of a
// deployment with no provider: the routes do not exist. The processes that have one are in
// `oidc-provider.test.ts`; what only an account that holds a provider's subject would show is in
// `CASE-AUTH-019` to `CASE-AUTH-022`.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

const routes: [string, string][] = [
  ["POST", "/api/auth/oidc/sign-in"],
  ["POST", "/api/auth/oidc/reauthenticate"],
  ["POST", "/api/auth/oidc/link"],
  ["POST", "/api/auth/oidc/sign-up/complete"],
  ["GET", "/api/auth/oidc/callback?code=a-code&state=a-state"],
];

describe("the routes of the identity provider", () => {
  for (const [method, path] of routes) {
    it(`CONF-AUTH-015: ${method} ${path.split("?")[0]} answers 404 not_found and sets no cookie`, async () => {
      const response = await plainFetch(path, { method, headers: proof, redirect: "manual" });

      expect(response.status).toBe(404);
      expect(((await response.json()) as { code: string }).code).toBe("not_found");
      expect(response.headers.get("set-cookie")).toBeNull();
    });
  }
});
