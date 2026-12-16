import { organizationGet, organizationLeave, organizationMemberRemove } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { signUpAccount, withSession } from "../src/account.js";
import { createdBy } from "./support.js";

const NOBODY = "00000000-0000-4000-8000-000000000000";

// Leaving and removing (C11, ADR-0044, ADR-0069). What needs a second member, which needs an
// invitation, is in `CASE-ORG-025` to `CASE-ORG-028`: here the creator is the only member.
describe("leaving an organization and removing a member", () => {
  it("CONF-ORG-011: the only owner cannot leave or remove themselves, and keeps the organization", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const left = await organizationLeave({
      path: { organization_id: created.id },
      headers: withSession(owner.cookie),
    });
    const removed = await organizationMemberRemove({
      path: { organization_id: created.id, account_id: owner.accountId },
      headers: withSession(owner.cookie),
    });

    expect([left.response?.status, (left.error as { code: string }).code]).toEqual([
      409,
      "conflict",
    ]);
    expect([removed.response?.status, (removed.error as { code: string }).code]).toEqual([
      409,
      "conflict",
    ]);
    const after = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: owner.cookie },
    });
    expect(after.data?.role).toBe("owner");
  });

  it("CONF-ORG-011: with no session it is 401, and for an account that is no member it is 404", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const anonymous = await organizationLeave({ path: { organization_id: created.id } });
    const foreignLeave = await organizationLeave({
      path: { organization_id: created.id },
      headers: withSession(stranger.cookie),
    });
    const foreignRemoval = await organizationMemberRemove({
      path: { organization_id: created.id, account_id: owner.accountId },
      headers: withSession(stranger.cookie),
    });
    const unknownTarget = await organizationMemberRemove({
      path: { organization_id: created.id, account_id: NOBODY },
      headers: withSession(owner.cookie),
    });

    expect(anonymous.response?.status).toBe(401);
    expect((anonymous.error as { code: string }).code).toBe("unauthenticated");
    for (const answer of [foreignLeave, foreignRemoval, unknownTarget]) {
      expect(answer.response?.status).toBe(404);
      expect((answer.error as { code: string }).code).toBe("not_found");
    }
  });

  it("CONF-ORG-011: an identifier that is not one is 422", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const { response, error } = await organizationMemberRemove({
      path: { organization_id: created.id, account_id: "not-an-id" },
      headers: withSession(owner.cookie),
    });

    expect(response?.status).toBe(422);
    expect((error as { code: string }).code).toBe("validation_failed");
  });
});
