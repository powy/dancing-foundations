import {
  invitationAccept,
  invitationLookup,
  organizationGet,
  organizationInvitationCreate,
  organizationInvitationResend,
  organizationInvitationRevoke,
} from "@app/api-client";
import { describe, expect, it } from "vitest";
import {
  newAddress,
  proofHeaders,
  signUpAccount,
  tokenInMail,
  waitForMail,
  withSession,
} from "../src/account.js";
import { plainFetch } from "../src/http.js";
import { createdBy } from "./support.js";

// Invitations to an organization (C11, ADR-0044, ADR-0085). The link is read in the email the
// mail catcher received. What needs a second sender, a clock or a simultaneous request is in
// `CASE-ORG-014` to `CASE-ORG-024`.
describe("invitations", () => {
  it("CONF-ORG-006: an owner invites an address, the account with it accepts once and joins with the role", async () => {
    const owner = await signUpAccount();
    const guest = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const invited = await organizationInvitationCreate({
      path: { organization_id: created.id },
      body: { email: guest.email, role: "admin" },
      headers: withSession(owner.cookie),
    });
    const token = await tokenInMail(guest.email, "invitation");

    expect(invited.response?.status).toBe(201);
    expect(invited.data).toMatchObject({ email: guest.email, role: "admin" });
    expect(Object.keys(invited.data ?? {}).sort()).toEqual([
      "created_at",
      "email",
      "expires_at",
      "id",
      "role",
    ]);
    const seen = await invitationLookup({ body: { token }, headers: proofHeaders() });
    expect(seen.data).toMatchObject({
      organization_name: "Acme",
      email: guest.email,
      role: "admin",
    });
    const accepted = await invitationAccept({
      body: { token },
      headers: withSession(guest.cookie),
    });
    expect(accepted.response?.status).toBe(200);
    expect(accepted.data).toEqual({ organization_id: created.id, role: "admin" });
    const read = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: guest.cookie },
    });
    expect(read.data?.role).toBe("admin");
    // Single use: the same link is now one that says nothing more than "invalid".
    const again = await invitationAccept({ body: { token }, headers: withSession(guest.cookie) });
    expect([again.response?.status, (again.error as { code: string }).code]).toEqual([
      400,
      "invalid_link",
    ]);
  });

  it("CONF-ORG-007: an account with another address cannot accept, and the invitation stays open", async () => {
    const owner = await signUpAccount();
    const guest = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");
    await organizationInvitationCreate({
      path: { organization_id: created.id },
      body: { email: guest.email, role: "member" },
      headers: withSession(owner.cookie),
    });
    const token = await tokenInMail(guest.email, "invitation");

    const refused = await invitationAccept({
      body: { token },
      headers: withSession(stranger.cookie),
    });
    const accepted = await invitationAccept({
      body: { token },
      headers: withSession(guest.cookie),
    });

    expect([refused.response?.status, (refused.error as { code: string }).code]).toEqual([
      403,
      "forbidden",
    ]);
    expect(accepted.response?.status).toBe(200);
  });

  it("CONF-ORG-008: a revoked link and a link nobody sent are the same 400 invalid_link", async () => {
    const owner = await signUpAccount();
    const guest = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");
    const invited = await organizationInvitationCreate({
      path: { organization_id: created.id },
      body: { email: guest.email, role: "member" },
      headers: withSession(owner.cookie),
    });
    const token = await tokenInMail(guest.email, "invitation");

    const revoked = await organizationInvitationRevoke({
      path: { organization_id: created.id, invitation_id: invited.data?.id ?? "" },
      headers: withSession(owner.cookie),
    });
    const answers = [];
    for (const candidate of [token, "A".repeat(43), "short", ""]) {
      const lookedUp = await invitationLookup({
        body: { token: candidate },
        headers: proofHeaders(),
      });
      const accepted = await invitationAccept({
        body: { token: candidate },
        headers: withSession(guest.cookie),
      });
      answers.push(lookedUp, accepted);
    }

    expect(revoked.response?.status).toBe(204);
    expect(answers.map((answer) => answer.response?.status)).toEqual(Array(8).fill(400));
    expect(new Set(answers.map((answer) => (answer.error as { code: string }).code))).toEqual(
      new Set(["invalid_link"]),
    );
  });

  it("CONF-ORG-010: sending again mails a new link and kills the old one", async () => {
    const owner = await signUpAccount();
    const guest = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");
    const invited = await organizationInvitationCreate({
      path: { organization_id: created.id },
      body: { email: guest.email, role: "member" },
      headers: withSession(owner.cookie),
    });
    const oldToken = await tokenInMail(guest.email, "invitation");

    const resent = await organizationInvitationResend({
      path: { organization_id: created.id, invitation_id: invited.data?.id ?? "" },
      headers: withSession(owner.cookie),
    });
    await waitForMail(guest.email, 2);

    expect(resent.response?.status).toBe(200);
    expect(resent.data?.id).toBe(invited.data?.id);
    const old = await invitationLookup({ body: { token: oldToken }, headers: proofHeaders() });
    expect([old.response?.status, (old.error as { code: string }).code]).toEqual([
      400,
      "invalid_link",
    ]);
  });

  it("CONF-ORG-009: inviting needs a session, an address and a role the caller may give", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");
    const path = { organization_id: created.id };

    const anonymous = await organizationInvitationCreate({
      path,
      body: { email: newAddress(), role: "member" },
      headers: proofHeaders(),
    });
    const answers = [];
    for (const body of [
      { email: "not an address", role: "member" },
      { email: newAddress(), role: "boss" },
      { email: newAddress() },
      { email: newAddress(), role: "member", x: 1 },
    ]) {
      // The contract refuses these bodies: the generated client would not send them.
      const response = await plainFetch(`/api/orgs/${created.id}/invitations`, {
        method: "POST",
        headers: { ...withSession(owner.cookie), "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      answers.push([response.status, ((await response.json()) as { code: string }).code]);
    }
    const accept = await invitationAccept({
      body: { token: "A".repeat(43) },
      headers: proofHeaders(),
    });

    expect(anonymous.response?.status).toBe(401);
    expect(answers).toEqual(Array(4).fill([422, "validation_failed"]));
    expect(accept.response?.status).toBe(401);
  });
});
