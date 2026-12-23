import { organizationActivityList, organizationUpdate } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { signUpAccount, withSession } from "../src/account.js";
import { createdBy } from "./support.js";

// The activity of an organization (C11, ADR-0060, ADR-0077). The cases that need a member who is
// not an owner, or more events than the routes make in a test, are `CASE-ORG-035` to `CASE-ORG-037`.
describe("GET /api/orgs/{organization_id}/activity", () => {
  it("CONF-ORG-013: an owner reads what was done, newest first, with the actor and the target", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");
    const renamed = await organizationUpdate({
      path: { organization_id: created.id },
      body: { name: "Acme Corp" },
      headers: { ...withSession(owner.cookie), "If-Match": `"${created.version}"` },
    });
    expect(renamed.response?.status).toBe(200);

    const { response, data } = await organizationActivityList({
      path: { organization_id: created.id },
      headers: withSession(owner.cookie),
    });

    expect(response?.status).toBe(200);
    expect(response?.headers.get("cache-control")).toBe("private, no-store");
    expect(data?.next_cursor).toBeNull();
    expect(data?.items.map((item) => item.action)).toEqual([
      "organization.renamed",
      "organization.created",
    ]);
    for (const item of data?.items ?? []) {
      expect(item).toMatchObject({
        actor_type: "account",
        actor_id: owner.accountId,
        target_type: "organization",
        target_id: created.id,
        details: {},
      });
      expect(item.occurred_at).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/);
    }
  });

  it("CONF-ORG-013: with no session it is 401, and for an account that is no member it is 404", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const anonymous = await organizationActivityList({ path: { organization_id: created.id } });
    const foreign = await organizationActivityList({
      path: { organization_id: created.id },
      headers: withSession(stranger.cookie),
    });

    expect([anonymous.response?.status, (anonymous.error as { code: string }).code]).toEqual([
      401,
      "unauthenticated",
    ]);
    expect([foreign.response?.status, (foreign.error as { code: string }).code]).toEqual([
      404,
      "not_found",
    ]);
  });

  it("CONF-ORG-013: a cursor that is not one is 422 on the cursor, and a page size above the maximum is capped", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const refused = await organizationActivityList({
      path: { organization_id: created.id },
      query: { cursor: "not-a-cursor" },
      headers: withSession(owner.cookie),
    });
    const capped = await organizationActivityList({
      path: { organization_id: created.id },
      query: { limit: 100000 },
      headers: withSession(owner.cookie),
    });

    expect(refused.response?.status).toBe(422);
    expect(refused.error).toMatchObject({
      code: "validation_failed",
      errors: [{ location: ["query", "cursor"], code: "invalid" }],
    });
    expect(capped.response?.status).toBe(200);
  });
});
