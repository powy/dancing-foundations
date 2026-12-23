import { organizationGet, organizationLeave, organizationMemberRemove } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { proofHeaders, signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";
import { createdBy } from "./support.js";

const NOBODY = "00000000-0000-4000-8000-000000000000";

// Leaving and removing (C11, ADR-0044, ADR-0069). What needs a second member, which needs an
// invitation, is in `CASE-ORG-025` to `CASE-ORG-028`: here the creator is the only member, whose leaving deletes the organization.
describe("leaving an organization and removing a member", () => {
  it("CONF-ORG-011: the last member leaves with the organization's name typed, and it is deleted", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");
    const path = { organization_id: created.id };

    const unconfirmed = await organizationLeave({ path, headers: withSession(owner.cookie) });
    const wrong = await organizationLeave({
      path,
      body: { name: "Other" },
      headers: withSession(owner.cookie),
    });
    const stillThere = await organizationGet({ path, headers: { Cookie: owner.cookie } });
    const left = await organizationLeave({
      path,
      body: { name: "Acme" },
      headers: withSession(owner.cookie),
    });
    const after = await organizationGet({ path, headers: { Cookie: owner.cookie } });

    for (const refused of [unconfirmed, wrong]) {
      expect(refused.response?.status).toBe(422);
      expect(refused.error).toMatchObject({
        code: "validation_failed",
        errors: [{ location: ["body", "name"] }],
      });
    }
    expect(stillThere.response?.status).toBe(200);
    expect(left.response?.status).toBe(204);
    expect(left.response?.headers.get("cache-control")).toBe("private, no-store");
    expect(after.response?.status).toBe(404);
    expect((after.error as { code: string }).code).toBe("not_found");
  });

  it("CONF-ORG-011: removing oneself as the last member is refused, as there is no name to type", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const removed = await organizationMemberRemove({
      path: { organization_id: created.id, account_id: owner.accountId },
      headers: withSession(owner.cookie),
    });
    const after = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: owner.cookie },
    });

    expect(removed.response?.status).toBe(422);
    expect(after.data?.role).toBe("owner");
  });

  it("CONF-ORG-011: with no session it is 401, and for an account that is no member it is 404", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    // With no session, the request still carries the proof a browser sends; without it the
    // server refuses it as a cross-site request (403) before it looks for a session.
    const anonymous = await organizationLeave({
      path: { organization_id: created.id },
      headers: proofHeaders(),
    });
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

    // The generated client checks each request against the contract and never sends one it
    // refuses: this one goes by plain `fetch`, so that the server's own answer is seen.
    const response = await plainFetch(`/api/orgs/${created.id}/members/not-an-id`, {
      method: "DELETE",
      headers: withSession(owner.cookie),
    });

    expect(response.status).toBe(422);
    expect(((await response.json()) as { code: string }).code).toBe("validation_failed");
  });
});
