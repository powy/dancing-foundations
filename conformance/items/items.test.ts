import { itemsCreate, itemsDelete, itemsGet, itemsList } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { createdBy } from "../organizations/support.js";
import { proofHeaders, signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";

// The example entity (C03, ADR-0044, ADR-0054). What needs a member who is not an owner, a
// session time zone or the rows of a deleted organization is `CASE-ITEMS-001` to `CASE-ITEMS-008`.
const nobody = "00000000-0000-4000-8000-000000000000";
const instant = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$/;

async function itemOf(cookie: string, organizationId: string, title = "Chair") {
  const { response, data } = await itemsCreate({
    path: { organization_id: organizationId },
    body: { title },
    headers: withSession(cookie),
  });
  if (response?.status !== 201 || data === undefined) {
    throw new Error(`creating an item answered ${response?.status}`);
  }
  return data;
}

describe("POST /api/orgs/{organization_id}/items", () => {
  it("CONF-ITEMS-001: creates an item for the caller at version 1, then reads it and lists it", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");

    const { response, data } = await itemsCreate({
      path: { organization_id: organization.id },
      body: { title: "  Chair  ", description: "Oak" },
      headers: withSession(owner.cookie),
    });

    expect(response?.status).toBe(201);
    expect(data).toMatchObject({
      title: "Chair",
      description: "Oak",
      created_by: owner.accountId,
      version: 1,
    });
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect(response?.headers.get("location")).toBe(
      `/api/orgs/${organization.id}/items/${data?.id}`,
    );
    const read = await itemsGet({
      path: { organization_id: organization.id, item_id: data?.id ?? "" },
      headers: withSession(owner.cookie),
    });
    const listed = await itemsList({
      path: { organization_id: organization.id },
      headers: withSession(owner.cookie),
    });
    expect(read.data).toEqual(data);
    expect(listed.data?.items).toEqual([data]);
    expect(listed.data?.next_cursor).toBeNull();
  });

  it("CONF-ITEMS-002: writes every instant in UTC with six fractional digits", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");

    const item = await itemOf(owner.cookie, organization.id);

    expect(item.created_at).toMatch(instant);
    expect(item.updated_at).toMatch(instant);
  });

  it("CONF-ITEMS-003: refuses a title or description out of bounds and a field it does not know, and creates nothing", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const bodies = [
      { body: { title: "" }, field: "title" },
      { body: { title: "   " }, field: "title" },
      { body: { title: "x".repeat(201) }, field: "title" },
      { body: { title: "Chair", description: "x".repeat(5001) }, field: "description" },
      { body: { title: "a\u0000b" }, field: "title" },
      { body: { title: "Chair", description: "a\u0000b" }, field: "description" },
      { body: { title: "Chair", version: 7 }, field: "version" },
    ];

    // Plain `fetch`: the generated client refuses these bodies before it sends them.
    for (const { body, field } of bodies) {
      const response = await plainFetch(`/api/orgs/${organization.id}/items`, {
        method: "POST",
        headers: {
          ...proofHeaders(),
          ...withSession(owner.cookie),
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
      });
      expect(response.status).toBe(422);
      expect(await response.json()).toMatchObject({
        code: "validation_failed",
        errors: [{ location: ["body", field] }],
      });
    }
    const listed = await itemsList({
      path: { organization_id: organization.id },
      headers: withSession(owner.cookie),
    });
    expect(listed.data?.items).toEqual([]);
  });
});

describe("the items routes of an organization the caller is not in", () => {
  it("CONF-ITEMS-004: answer 401 with no session and the same 404 for a non-member and an unknown organization", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const item = await itemOf(owner.cookie, organization.id);
    const calls = (organizationId: string, headers: Record<string, string>) => [
      itemsCreate({ path: { organization_id: organizationId }, body: { title: "x" }, headers }),
      itemsList({ path: { organization_id: organizationId }, headers }),
      itemsGet({ path: { organization_id: organizationId, item_id: item.id }, headers }),
      itemsDelete({ path: { organization_id: organizationId, item_id: item.id }, headers }),
    ];

    const anonymous = await Promise.all(calls(organization.id, proofHeaders()));
    const foreign = await Promise.all(calls(organization.id, withSession(stranger.cookie)));
    const unknown = await Promise.all(calls(nobody, withSession(stranger.cookie)));

    for (const result of anonymous) {
      expect([result.response?.status, (result.error as { code: string }).code]).toEqual([
        401,
        "unauthenticated",
      ]);
    }
    for (const result of [...foreign, ...unknown]) {
      expect([result.response?.status, (result.error as { code: string }).code]).toEqual([
        404,
        "not_found",
      ]);
    }
    // Nothing was created or deleted by the refused calls.
    const kept = await itemsGet({
      path: { organization_id: organization.id, item_id: item.id },
      headers: withSession(owner.cookie),
    });
    expect(kept.response?.status).toBe(200);
  });
});

describe("the item of an organization", () => {
  it("CONF-ITEMS-005: is found only under its own organization: 404 under another, 404 for an unknown one, 422 for a malformed one", async () => {
    const owner = await signUpAccount();
    const first = await createdBy(owner.cookie, "First");
    const second = await createdBy(owner.cookie, "Second");
    const item = await itemOf(owner.cookie, first.id);
    const headers = withSession(owner.cookie);

    const elsewhere = await itemsGet({
      path: { organization_id: second.id, item_id: item.id },
      headers,
    });
    const unknown = await itemsGet({
      path: { organization_id: first.id, item_id: nobody },
      headers,
    });
    const malformed = await plainFetch(`/api/orgs/${first.id}/items/not-an-identifier`, {
      headers: { ...proofHeaders(), ...withSession(owner.cookie) },
    });
    const deletedElsewhere = await itemsDelete({
      path: { organization_id: second.id, item_id: item.id },
      headers,
    });

    expect(elsewhere.response?.status).toBe(404);
    expect(unknown.response?.status).toBe(404);
    expect(malformed.status).toBe(422);
    expect(deletedElsewhere.response?.status).toBe(404);
    const still = await itemsGet({
      path: { organization_id: first.id, item_id: item.id },
      headers,
    });
    expect(still.response?.status).toBe(200);
  });

  it("CONF-ITEMS-006: is deleted by an owner, then is gone, and deleting it again is 404", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const item = await itemOf(owner.cookie, organization.id);
    const options = {
      path: { organization_id: organization.id, item_id: item.id },
      headers: withSession(owner.cookie),
    };

    const deleted = await itemsDelete(options);
    const read = await itemsGet(options);
    const again = await itemsDelete(options);
    const listed = await itemsList({
      path: { organization_id: organization.id },
      headers: withSession(owner.cookie),
    });

    expect(deleted.response?.status).toBe(204);
    expect(deleted.response?.headers.get("cache-control")).toBe("no-store");
    expect(read.response?.status).toBe(404);
    expect(again.response?.status).toBe(404);
    expect(listed.data?.items).toEqual([]);
  });
});

describe("GET /api/orgs/{organization_id}/items", () => {
  it("CONF-ITEMS-007: lists only the organization's items, newest first, and pages with a cursor", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const other = await createdBy(owner.cookie, "Other");
    const first = await itemOf(owner.cookie, organization.id, "First");
    const second = await itemOf(owner.cookie, organization.id, "Second");
    const third = await itemOf(owner.cookie, organization.id, "Third");
    await itemOf(owner.cookie, other.id, "Elsewhere");
    const headers = withSession(owner.cookie);

    const page = await itemsList({
      path: { organization_id: organization.id },
      query: { limit: 2 },
      headers,
    });
    const next = await itemsList({
      path: { organization_id: organization.id },
      query: { limit: 2, cursor: page.data?.next_cursor ?? "" },
      headers,
    });

    expect(page.response?.status).toBe(200);
    expect(page.response?.headers.get("cache-control")).toBe("no-store");
    expect(page.data?.items.map((item) => item.id)).toEqual([third.id, second.id]);
    expect(next.data?.items.map((item) => item.id)).toEqual([first.id]);
    expect(next.data?.next_cursor).toBeNull();
  });

  it("CONF-ITEMS-008: sorts by each declared order, and refuses an unknown one and a cursor made for another", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const headers = withSession(owner.cookie);
    const pear = await itemOf(owner.cookie, organization.id, "pear");
    const apple = await itemOf(owner.cookie, organization.id, "apple");
    const fig = await itemOf(owner.cookie, organization.id, "fig");
    const walk = async (sort: "-created_at" | "created_at" | "title,-created_at") => {
      const found: string[] = [];
      let cursor: string | undefined;
      do {
        const { data } = await itemsList({
          path: { organization_id: organization.id },
          query: { sort, limit: 1, ...(cursor === undefined ? {} : { cursor }) },
          headers,
        });
        found.push(...(data?.items ?? []).map((item) => item.id));
        cursor = data?.next_cursor ?? undefined;
      } while (cursor !== undefined);
      return found;
    };

    expect(await walk("-created_at")).toEqual([fig.id, apple.id, pear.id]);
    expect(await walk("created_at")).toEqual([pear.id, apple.id, fig.id]);
    expect(await walk("title,-created_at")).toEqual([apple.id, fig.id, pear.id]);

    const page = await itemsList({
      path: { organization_id: organization.id },
      query: { limit: 1 },
      headers,
    });
    const unknown = await plainFetch(`/api/orgs/${organization.id}/items?sort=description`, {
      headers: { ...proofHeaders(), ...withSession(owner.cookie) },
    });
    const otherOrder = await itemsList({
      path: { organization_id: organization.id },
      query: { sort: "created_at", cursor: page.data?.next_cursor ?? "" },
      headers,
    });

    expect(unknown.status).toBe(422);
    expect(await unknown.json()).toMatchObject({
      code: "validation_failed",
      errors: [{ location: ["query", "sort"] }],
    });
    expect(otherOrder.response?.status).toBe(422);
    expect(otherOrder.error).toMatchObject({
      errors: [{ location: ["query", "cursor"], code: "invalid" }],
    });
  });

  it("CONF-ITEMS-007: refuses a cursor that is not one and one made for another organization", async () => {
    const owner = await signUpAccount();
    const organization = await createdBy(owner.cookie, "Acme");
    const other = await createdBy(owner.cookie, "Other");
    await itemOf(owner.cookie, organization.id, "One");
    await itemOf(owner.cookie, organization.id, "Two");
    const headers = withSession(owner.cookie);
    const page = await itemsList({
      path: { organization_id: organization.id },
      query: { limit: 1 },
      headers,
    });

    const garbage = await itemsList({
      path: { organization_id: organization.id },
      query: { cursor: "not-a-cursor" },
      headers,
    });
    const foreign = await itemsList({
      path: { organization_id: other.id },
      query: { cursor: page.data?.next_cursor ?? "" },
      headers,
    });

    for (const refused of [garbage, foreign]) {
      expect(refused.response?.status).toBe(422);
      expect(refused.error).toMatchObject({
        code: "validation_failed",
        errors: [{ location: ["query", "cursor"], code: "invalid" }],
      });
    }
  });
});
