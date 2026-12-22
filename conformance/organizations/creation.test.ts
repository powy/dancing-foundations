import { organizationCreate, organizationGet, organizationUpdate } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { proofHeaders, signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";
import { createdBy } from "./support.js";

// Creating an organization and its general page (C11, ADR-0054, ADR-0067). Each case signs up its
// own accounts through the email of the mail catcher. What needs a role other than the creator's,
// or the personal organization (whose identifier no route gives), is in `CASE-ORG-007` to
// `CASE-ORG-010`.
const someOrganization = "00000000-0000-4000-8000-000000000000";

describe("POST /api/orgs", () => {
  it("CONF-ORG-002: creates an organization whose owner is the caller, with its version and address", async () => {
    const account = await signUpAccount();

    const { response, data } = await organizationCreate({
      body: { name: "  Acme  " },
      headers: withSession(account.cookie),
    });

    expect(response?.status).toBe(201);
    expect(data).toMatchObject({ name: "Acme", is_personal: false, role: "owner", version: 1 });
    expect(response?.headers.get("etag")).toBe(`"${data?.version}"`);
    expect(response?.headers.get("location")).toBe(`/api/orgs/${data?.id}`);
    expect(response?.headers.get("cache-control")).toBe("no-store");
  });

  it("CONF-ORG-002: answers 401 unauthenticated with no session", async () => {
    const { response, error } = await organizationCreate({
      body: { name: "Acme" },
      headers: proofHeaders(),
    });

    expect(response?.status).toBe(401);
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-ORG-002: refuses a name that is empty, blank, too long or missing, and a field it does not know", async () => {
    const account = await signUpAccount();
    const bodies = [
      { name: "" },
      { name: "   " },
      { name: "x".repeat(101) },
      {},
      { name: "A", x: 1 },
    ];
    // The generated client never sends a request the contract refuses: plain `fetch` does.
    const answers = [];
    for (const body of bodies) {
      const response = await plainFetch("/api/orgs", {
        method: "POST",
        headers: { ...withSession(account.cookie), "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      answers.push([response.status, ((await response.json()) as { code: string }).code]);
    }

    expect(answers).toEqual(Array(bodies.length).fill([422, "validation_failed"]));
  });
});

describe("GET /api/orgs/{organization_id}", () => {
  it("CONF-ORG-003: a member reads the organization, with the role it holds and its version", async () => {
    const account = await signUpAccount();
    const created = await createdBy(account.cookie, "Acme");

    const { response, data } = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: account.cookie },
    });

    expect(response?.status).toBe(200);
    expect(data).toEqual(created);
    expect(response?.headers.get("etag")).toBe(`"${created.version}"`);
    expect(response?.headers.get("cache-control")).toBe("no-store");
  });

  it("CONF-ORG-003: another account and an unknown organization are answered alike, 404 not_found", async () => {
    const owner = await signUpAccount();
    const stranger = await signUpAccount();
    const created = await createdBy(owner.cookie, "Acme");

    const foreign = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: stranger.cookie },
    });
    const unknown = await organizationGet({
      path: { organization_id: someOrganization },
      headers: { Cookie: stranger.cookie },
    });
    const renamed = await organizationUpdate({
      path: { organization_id: created.id },
      body: { name: "Taken over" },
      headers: { ...withSession(stranger.cookie), "If-Match": `"${created.version}"` },
    });

    expect(foreign.response?.status).toBe(404);
    expect(unknown.response?.status).toBe(404);
    expect(renamed.response?.status).toBe(404);
    expect({ ...(foreign.error as object), request_id: undefined }).toEqual({
      ...(unknown.error as object),
      request_id: undefined,
    });
    expect((foreign.error as { code: string }).code).toBe("not_found");
    const after = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: owner.cookie },
    });
    expect(after.data?.name).toBe("Acme");
  });
});

describe("PATCH /api/orgs/{organization_id}", () => {
  it("CONF-ORG-004: renames with the version read, which gives the next version", async () => {
    const account = await signUpAccount();
    const created = await createdBy(account.cookie, "Acme");

    const { response, data } = await organizationUpdate({
      path: { organization_id: created.id },
      body: { name: " Acme Corp " },
      headers: { ...withSession(account.cookie), "If-Match": `"${created.version}"` },
    });

    expect(response?.status).toBe(200);
    expect(data).toMatchObject({ id: created.id, name: "Acme Corp", version: created.version + 1 });
    expect(response?.headers.get("etag")).toBe(`"${data?.version}"`);
    const read = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: account.cookie },
    });
    expect(read.data).toEqual(data);
  });

  it("CONF-ORG-004: refuses a change with no If-Match (428), and the second of two from one version (412)", async () => {
    const account = await signUpAccount();
    const created = await createdBy(account.cookie, "Acme");
    const headers = { ...withSession(account.cookie), "If-Match": `"${created.version}"` };

    const without = await organizationUpdate({
      path: { organization_id: created.id },
      body: { name: "One" },
      headers: withSession(account.cookie),
    });
    const first = await organizationUpdate({
      path: { organization_id: created.id },
      body: { name: "Two" },
      headers,
    });
    const second = await organizationUpdate({
      path: { organization_id: created.id },
      body: { name: "Three" },
      headers,
    });

    expect(without.response?.status).toBe(428);
    expect((without.error as { code: string }).code).toBe("precondition_required");
    expect(first.response?.status).toBe(200);
    expect(second.response?.status).toBe(412);
    expect((second.error as { code: string }).code).toBe("precondition_failed");
    const read = await organizationGet({
      path: { organization_id: created.id },
      headers: { Cookie: account.cookie },
    });
    expect(read.data?.name).toBe("Two");
  });

  it("CONF-ORG-004: accepts a weak tag, changes nothing for an empty change, and refuses to clear the name", async () => {
    const account = await signUpAccount();
    const created = await createdBy(account.cookie, "Acme");
    const headers = (tag: string) => ({ ...withSession(account.cookie), "If-Match": tag });
    const path = { organization_id: created.id };

    const empty = await organizationUpdate({ path, body: {}, headers: headers(`"1"`) });
    const cleared = await organizationUpdate({
      path,
      body: { name: null } as unknown as { name: string },
      headers: headers(`"1"`),
    });
    const weak = await organizationUpdate({
      path,
      body: { name: "Weak" },
      headers: headers(`W/"1"`),
    });

    expect(empty.response?.status).toBe(200);
    expect(empty.data?.version).toBe(1);
    expect(cleared.response?.status).toBe(422);
    expect((cleared.error as { code: string }).code).toBe("validation_failed");
    expect(weak.response?.status).toBe(200);
    expect(weak.data).toMatchObject({ name: "Weak", version: 2 });
  });
});

describe("POST /api/orgs with an Idempotency-Key", () => {
  const keyed = (cookie: string, key: string) => ({
    ...withSession(cookie),
    "Idempotency-Key": key,
  });

  it("CONF-ORG-016: returns the first response to a request sent again, whose organization is the same one", async () => {
    const account = await signUpAccount();
    const key = crypto.randomUUID();
    const send = () =>
      organizationCreate({ body: { name: "Acme" }, headers: keyed(account.cookie, key) });

    const first = await send();
    const again = await send();
    const unkeyed = await createdBy(account.cookie, "Acme");

    expect(first.response?.status).toBe(201);
    expect(again.response?.status).toBe(201);
    expect(again.data).toEqual(first.data);
    for (const name of ["location", "etag", "cache-control"]) {
      expect(again.response?.headers.get(name)).toBe(first.response?.headers.get(name));
    }
    expect(unkeyed.id).not.toBe(first.data?.id);
  });

  it("CONF-ORG-016: refuses a key used with another name, and a value that is not a UUID", async () => {
    const account = await signUpAccount();
    const key = crypto.randomUUID();
    const first = await organizationCreate({
      body: { name: "Acme" },
      headers: keyed(account.cookie, key),
    });

    const otherName = await organizationCreate({
      body: { name: "Beta" },
      headers: keyed(account.cookie, key),
    });
    const malformed = await organizationCreate({
      body: { name: "Acme" },
      headers: keyed(account.cookie, "not-a-key"),
    });

    expect(otherName.response?.status).toBe(422);
    expect(otherName.error).toMatchObject({ code: "idempotency_key_reused" });
    expect(JSON.stringify(otherName.error)).not.toContain(first.data?.id ?? "?");
    expect(malformed.response?.status).toBe(422);
    expect(malformed.error).toMatchObject({
      code: "validation_failed",
      errors: [{ location: ["header", "Idempotency-Key"], code: "invalid_format" }],
    });
  });
});

describe("the limit of organizations per account", () => {
  // The default of `APP_MAX_ORGANIZATIONS_PER_ACCOUNT`, which the suite's stack leaves unset.
  const limit = 20;

  it("CONF-ORG-018: refuses the creation beyond the limit, and still replays an earlier one", async () => {
    const account = await signUpAccount();
    const key = crypto.randomUUID();
    const first = await organizationCreate({
      body: { name: "Org 1" },
      headers: { ...withSession(account.cookie), "Idempotency-Key": key },
    });
    for (let index = 2; index <= limit; index += 1) {
      await createdBy(account.cookie, `Org ${index}`);
    }

    const beyond = await organizationCreate({
      body: { name: "One too many" },
      headers: withSession(account.cookie),
    });
    const replay = await organizationCreate({
      body: { name: "Org 1" },
      headers: { ...withSession(account.cookie), "Idempotency-Key": key },
    });

    expect(beyond.response?.status).toBe(409);
    expect(beyond.error).toMatchObject({ code: "organization_limit_reached" });
    expect(replay.response?.status).toBe(201);
    expect(replay.data).toEqual(first.data);
  });
});
