import { organizationGet, organizationMemberUpdate } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";
import { createdBy } from "./support.js";

// The roles of an organization (C11, ADR-0044, ADR-0069). What needs a second member, which needs
// an invitation, is in `CASE-ORG-011` to `CASE-ORG-013`: here the creator is the only member.
describe("PATCH /api/orgs/{organization_id}/members/{account_id}", () => {
  it("CONF-ORG-005: the only owner cannot give up the role, and keeps it", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const answers = [];
    for (const role of ["admin", "member"] as const) {
      const { response, error } = await organizationMemberUpdate({
        path: { organization_id: created.id, account_id: owner.accountId },
        body: { role },
        headers: withSession(owner.cookie),
      });
      answers.push([response?.status, (error as { code: string }).code]);
    }

    expect(answers).toEqual([
      [409, "conflict"],
      [409, "conflict"],
    ]);
    const after = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: owner.cookie },
    });
    expect(after.data?.role).toBe("owner");
  });

  it("CONF-ORG-005: asking for the role already held is 200 with the member", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const { response, data } = await organizationMemberUpdate({
      path: { organization_id: created.id, account_id: owner.accountId },
      body: { role: "owner" },
      headers: withSession(owner.cookie),
    });

    expect(response?.status).toBe(200);
    expect(data).toEqual({ account_id: owner.accountId, role: "owner" });
    expect(response?.headers.get("cache-control")).toBe("private, no-store");
  });

  it("CONF-ORG-005: refuses a role that does not exist and a field it does not know", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    // The generated client checks each request against the contract and never sends one it
    // refuses: these go by plain `fetch`, so that the server's own answer is seen.
    const answers = [];
    for (const body of [{ role: "boss" }, { role: "owner", x: 1 }, {}]) {
      const response = await plainFetch(`/api/orgs/${created.id}/members/${owner.accountId}`, {
        method: "PATCH",
        headers: { ...withSession(owner.cookie), "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      answers.push([response.status, ((await response.json()) as { code: string }).code]);
    }

    expect(answers).toEqual(Array(3).fill([422, "validation_failed"]));
  });

  it("CONF-ORG-005: an account with no place in the organization is 404, and so is a caller who is no member", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const unknownTarget = await organizationMemberUpdate({
      path: { organization_id: created.id, account_id: stranger.accountId },
      body: { role: "admin" },
      headers: withSession(owner.cookie),
    });
    const foreignCaller = await organizationMemberUpdate({
      path: { organization_id: created.id, account_id: owner.accountId },
      body: { role: "member" },
      headers: withSession(stranger.cookie),
    });

    expect(unknownTarget.response?.status).toBe(404);
    expect(foreignCaller.response?.status).toBe(404);
    expect((unknownTarget.error as { code: string }).code).toBe("not_found");
    expect((foreignCaller.error as { code: string }).code).toBe("not_found");
  });
});
