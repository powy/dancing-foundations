import { organizationDelete, organizationGet } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { proofHeaders, signUpAccount, withSession } from "../src/account.js";
import { createdBy } from "./support.js";

// Deleting an organization (C11, ADR-0070). What needs a second member or the personal
// organization is in `CASE-ORG-030` to `CASE-ORG-034`.
describe("deleting an organization", () => {
  it("CONF-ORG-012: a wrong name is 422 on the field name and deletes nothing; the right one is 204 and the organization is then 404", async () => {
    const owner = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const wrong = await organizationDelete({
      path: { organization_id: created.id },
      body: { name: "Other" },
      headers: withSession(owner.cookie),
    });
    expect(wrong.response?.status).toBe(422);
    expect((wrong.error as { code: string }).code).toBe("validation_failed");
    const kept = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: owner.cookie },
    });
    expect(kept.data?.name).toBe("Acme");

    const deleted = await organizationDelete({
      path: { organization_id: created.id },
      body: { name: "Acme" },
      headers: withSession(owner.cookie),
    });
    expect(deleted.response?.status).toBe(204);
    expect(deleted.response?.headers.get("cache-control")).toBe("private, no-store");
    const gone = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: owner.cookie },
    });
    expect(gone.response?.status).toBe(404);
  });

  it("CONF-ORG-012: with no session it is 401, and for an account that is no member it is 404", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const anonymous = await organizationDelete({
      path: { organization_id: created.id },
      body: { name: "Acme" },
      headers: proofHeaders(),
    });
    const foreign = await organizationDelete({
      path: { organization_id: created.id },
      body: { name: "Acme" },
      headers: withSession(stranger.cookie),
    });

    expect(anonymous.response?.status).toBe(401);
    expect((anonymous.error as { code: string }).code).toBe("unauthenticated");
    expect(foreign.response?.status).toBe(404);
    expect((foreign.error as { code: string }).code).toBe("not_found");
    const kept = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: owner.cookie },
    });
    expect(kept.response?.status).toBe(200);
  });
});
