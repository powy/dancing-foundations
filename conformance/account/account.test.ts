import { accountGet, accountSignInMethodsList, organizationGet } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";

// The account and its sign-in methods (C02, ADR-0070): what a client sees without a session, and
// where a new account lands (ADR-0054). The rest of what a session reads is in `CASE-AUTH-016`.
describe("GET /api/account and /api/account/sign-in-methods", () => {
  it("CONF-AUTH-012: reading the account answers 401 unauthenticated, no-store, with no session", async () => {
    const { response, error } = await accountGet();

    expect(response?.status).toBe(401);
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-012: reading the sign-in methods answers 401 unauthenticated, no-store, with no session", async () => {
    const { response, error } = await accountSignInMethodsList();

    expect(response?.status).toBe(401);
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-012: answers 401 for a session token that is unknown or not a token", async () => {
    const answers = [];
    for (const path of ["/api/account", "/api/account/sign-in-methods"]) {
      for (const token of ["not-a-token", "A".repeat(43)]) {
        const response = await plainFetch(path, { headers: { Cookie: `session=${token}` } });
        answers.push([response.status, ((await response.json()) as { code: string }).code]);
      }
    }

    expect(answers).toEqual(Array(4).fill([401, "unauthenticated"]));
  });

  it("CONF-AUTH-050: a new account's default organization is its personal one, which it owns", async () => {
    const account = await signUpAccount();
    const headers = withSession(account.cookie);

    const { response, data } = await accountGet({ headers });

    expect(response?.status).toBe(200);
    const organizationId = data?.default_organization_id ?? "";
    const organization = await organizationGet({
      path: { organization_id: organizationId },
      headers,
    });
    expect(organization.data).toMatchObject({
      id: organizationId,
      is_personal: true,
      name: null,
      role: "owner",
    });
  });
});
