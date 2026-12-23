import {
  organizationInvitationCreate,
  organizationInvitationList,
  organizationInvitationRevoke,
  organizationMemberList,
} from "@app/api-client";
import { describe, expect, it } from "vitest";
import { newAddress, signUpAccount, withSession } from "../src/account.js";
import { createdBy } from "./support.js";

// The lists of an organization's members and pending invitations (C11, ADR-0045, ADR-0060). The
// cases that need a member of each role, an expired invitation or more rows than the rate limit
// of sending allows are `CASE-ORG-038` to `CASE-ORG-041`.
describe("GET /api/orgs/{organization_id}/members", () => {
  it("CONF-ORG-014: a member reads the list with what the caller may do, not cached", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const { response, data } = await organizationMemberList({
      path: { organization_id: created.id },
      headers: withSession(owner.cookie),
    });

    expect(response?.status).toBe(200);
    expect(response?.headers.get("cache-control")).toBe("private, no-store");
    expect(data?.next_cursor).toBeNull();
    expect(data?.role).toBe("owner");
    expect(data?.can_invite_roles).toEqual(["owner", "admin", "member"]);
    expect(data?.items).toHaveLength(1);
    const [item] = data?.items ?? [];
    expect(item).toMatchObject({
      account_id: owner.accountId,
      display_name: null,
      email: owner.email,
      role: "owner",
      can_change_role_to: ["admin", "member"],
      can_remove: false,
    });
    expect(item?.joined_at).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/);
  });

  it("CONF-ORG-014: with no session it is 401, for no member and no organization 404", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const anonymous = await organizationMemberList({ path: { organization_id: created.id } });
    const foreign = await organizationMemberList({
      path: { organization_id: created.id },
      headers: withSession(stranger.cookie),
    });
    const unknown = await organizationMemberList({
      path: { organization_id: "018f0000-0000-7000-8000-000000000001" },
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
    expect([unknown.response?.status, (unknown.error as { code: string }).code]).toEqual([
      404,
      "not_found",
    ]);
  });

  it("CONF-ORG-014: a cursor that is not one is 422 on the cursor, and a page size above the maximum is capped", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const refused = await organizationMemberList({
      path: { organization_id: created.id },
      query: { cursor: "not-a-cursor" },
      headers: withSession(owner.cookie),
    });
    const capped = await organizationMemberList({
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

describe("GET /api/orgs/{organization_id}/invitations", () => {
  it("CONF-ORG-015: an owner reads the pending invitations, newest first, and a revoked one is gone", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");
    const first = await organizationInvitationCreate({
      path: { organization_id: created.id },
      body: { email: newAddress(), role: "member" },
      headers: withSession(owner.cookie),
    });
    const second = await organizationInvitationCreate({
      path: { organization_id: created.id },
      body: { email: newAddress(), role: "admin" },
      headers: withSession(owner.cookie),
    });

    const listed = await organizationInvitationList({
      path: { organization_id: created.id },
      headers: withSession(owner.cookie),
    });

    expect(listed.response?.status).toBe(200);
    expect(listed.response?.headers.get("cache-control")).toBe("private, no-store");
    expect(listed.data?.next_cursor).toBeNull();
    expect(listed.data?.items.map((item) => item.id)).toEqual([second.data?.id, first.data?.id]);
    expect(listed.data?.items[0]).toMatchObject({
      email: second.data?.email,
      role: "admin",
      invited_by: owner.accountId,
      expired: false,
      can_manage: true,
    });
    expect(Object.keys(listed.data?.items[0] ?? {}).sort()).toEqual([
      "can_manage",
      "created_at",
      "email",
      "expired",
      "expires_at",
      "id",
      "invited_by",
      "role",
    ]);

    const revoked = await organizationInvitationRevoke({
      path: { organization_id: created.id, invitation_id: second.data?.id ?? "" },
      headers: withSession(owner.cookie),
    });
    const after = await organizationInvitationList({
      path: { organization_id: created.id },
      headers: withSession(owner.cookie),
    });

    expect(revoked.response?.status).toBe(204);
    expect(after.data?.items.map((item) => item.id)).toEqual([first.data?.id]);
  });

  it("CONF-ORG-015: with no session it is 401 and for an account that is no member 404", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const anonymous = await organizationInvitationList({ path: { organization_id: created.id } });
    const foreign = await organizationInvitationList({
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

  it("CONF-ORG-015: a cursor that is not one is 422 on the cursor, and a page size above the maximum is capped", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const refused = await organizationInvitationList({
      path: { organization_id: created.id },
      query: { cursor: "not-a-cursor" },
      headers: withSession(owner.cookie),
    });
    const capped = await organizationInvitationList({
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
