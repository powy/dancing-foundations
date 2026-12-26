import {
  accountGet,
  accountProfileGet,
  accountProfileUpdate,
  organizationMemberList,
  type ProfileChange,
} from "@app/api-client";
import { describe, expect, it } from "vitest";
import { createdBy } from "../organizations/support.js";
import { proofHeaders, signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";

// The profile of an account (ADR-0072), changed under optimistic locking (ADR-0067). What the
// statement that writes it guarantees by itself is in `CASE-CONC-004`.
const PROFILE = "/api/account/profile";

function change(cookie: string, body: ProfileChange, ifMatch: string) {
  return accountProfileUpdate({
    body,
    headers: { ...withSession(cookie), "If-Match": ifMatch },
  });
}

async function read(cookie: string) {
  const { response, data } = await accountProfileGet({ headers: withSession(cookie) });
  if (data === undefined) throw new Error(`the profile answered ${response?.status}`);
  return { ...data, tag: response?.headers.get("etag") ?? "" };
}

describe("GET and PATCH /api/account/profile", () => {
  it("CONF-CONC-002: answers 401 unauthenticated, no-store, with no usable session, before the body is validated", async () => {
    const answers = [];
    for (const method of ["GET", "PATCH"]) {
      for (const cookie of [undefined, `__Host-session=${"A".repeat(43)}`]) {
        const response = await plainFetch(PROFILE, {
          method,
          headers: {
            ...proofHeaders(),
            ...(cookie === undefined ? {} : { Cookie: cookie }),
            ...(method === "PATCH"
              ? { "Content-Type": "application/json", "If-Match": '"1"' }
              : {}),
          },
          ...(method === "PATCH" ? { body: JSON.stringify({ not_a_field: true }) } : {}),
        });
        answers.push([
          response.status,
          response.headers.get("cache-control"),
          ((await response.json()) as { code: string }).code,
        ]);
      }
    }

    expect(answers).toEqual(Array(4).fill([401, "no-store", "unauthenticated"]));
  });

  it("CONF-CONC-002: refuses a change without the CSRF proof", async () => {
    const account = await signUpAccount();

    const { response, error } = await accountProfileUpdate({
      headers: { Cookie: account.cookie, "If-Match": '"1"' },
      body: { display_name: "Ada" },
    });

    expect(response?.status).toBe(403);
    expect((error as { code: string }).code).toBe("csrf_failed");
    expect((await read(account.cookie)).display_name).toBeNull();
  });

  it("CONF-CONC-003: gives the account a name, which its other readings show", async () => {
    const account = await signUpAccount();
    const other = await signUpAccount();
    const organization = await createdBy(account.cookie, "Acme");
    const headers = withSession(account.cookie);
    const first = await accountProfileGet({ headers });
    expect(first.response?.status).toBe(200);
    expect(first.response?.headers.get("cache-control")).toBe("no-store");
    expect(first.data?.display_name).toBeNull();
    const tag = first.response?.headers.get("etag") ?? "";
    expect(tag).toBe(`"${first.data?.version}"`);

    const changed = await change(account.cookie, { display_name: "  Ada Lovelace " }, tag);

    expect(changed.response?.status).toBe(200);
    expect(changed.response?.headers.get("cache-control")).toBe("no-store");
    expect(changed.data?.display_name).toBe("Ada Lovelace");
    expect(changed.data?.version).not.toBe(first.data?.version);
    const newTag = changed.response?.headers.get("etag");
    expect(newTag).toBe(`"${changed.data?.version}"`);
    expect(await read(account.cookie)).toEqual({ ...changed.data, tag: newTag });
    expect((await accountGet({ headers })).data?.display_name).toBe("Ada Lovelace");
    const members = await organizationMemberList({
      path: { organization_id: organization.id },
      headers,
    });
    expect(members.data?.items.map((member) => member.display_name)).toEqual(["Ada Lovelace"]);
    expect((await read(other.cookie)).display_name).toBeNull();
  });

  it("CONF-CONC-003: null clears the name, and a change that names nothing changes nothing", async () => {
    const account = await signUpAccount();
    const { tag } = await read(account.cookie);
    await change(account.cookie, { display_name: "Ada" }, tag);
    const named = await read(account.cookie);

    const empty = await change(account.cookie, {}, named.tag);
    expect(empty.response?.status).toBe(200);
    expect(empty.data).toEqual({ display_name: "Ada", version: named.version });
    expect((await change(account.cookie, {}, tag)).response?.status).toBe(412);

    const cleared = await change(account.cookie, { display_name: null }, named.tag);
    expect(cleared.response?.status).toBe(200);
    expect(cleared.data?.display_name).toBeNull();
    expect((await read(account.cookie)).display_name).toBeNull();
  });

  it("CONF-CONC-004: refuses the second of two changes made from the same version with 412", async () => {
    const account = await signUpAccount();
    const { tag } = await read(account.cookie);

    const first = await change(account.cookie, { display_name: "Ada" }, tag);
    const second = await change(account.cookie, { display_name: "Grace" }, tag);

    expect(first.response?.status).toBe(200);
    expect(second.response?.status).toBe(412);
    expect((second.error as { code: string }).code).toBe("precondition_failed");
    expect((await read(account.cookie)).display_name).toBe("Ada");
  });

  it("CONF-CONC-004: lets exactly one of several simultaneous changes through", async () => {
    const account = await signUpAccount();
    const { tag } = await read(account.cookie);

    const answers = await Promise.all(
      ["Ada", "Grace", "Edith", "Joan"].map((name) =>
        change(account.cookie, { display_name: name }, tag),
      ),
    );

    const statuses = answers.map(({ response }) => response?.status).sort();
    expect(statuses).toEqual([200, 412, 412, 412]);
    const winner = answers.find(({ response }) => response?.status === 200);
    expect((await read(account.cookie)).display_name).toBe(winner?.data?.display_name);
  });

  it("CONF-CONC-004: refuses a change without If-Match with 428, and accepts a weak tag", async () => {
    const account = await signUpAccount();
    const { tag } = await read(account.cookie);

    const { response, error } = await accountProfileUpdate({
      headers: withSession(account.cookie),
      body: { display_name: "Ada" },
    });

    expect(response?.status).toBe(428);
    expect((error as { code: string }).code).toBe("precondition_required");
    expect((await read(account.cookie)).display_name).toBeNull();
    const weak = await change(account.cookie, { display_name: "Ada" }, `W/${tag}`);
    expect(weak.response?.status).toBe(200);
  });

  it("CONF-CONC-005: refuses a name or a field the profile cannot hold with 422, and changes nothing", async () => {
    const account = await signUpAccount();
    const before = await read(account.cookie);
    const refused: [Record<string, unknown>, string, string][] = [
      [{ display_name: "" }, "display_name", "string_too_short"],
      [{ display_name: "   " }, "display_name", "string_too_short"],
      [{ display_name: "a".repeat(101) }, "display_name", "string_too_long"],
      [{ display_name: "A\u0000da" }, "display_name", "invalid_format"],
      [{ display_name: 7 }, "display_name", "invalid_type"],
      [{ version: 9 }, "version", "unknown_field"],
      [{ email: "ada@example.org" }, "email", "unknown_field"],
    ];

    for (const [body, field, code] of refused) {
      const response = await plainFetch(PROFILE, {
        method: "PATCH",
        headers: {
          ...withSession(account.cookie),
          "Content-Type": "application/json",
          "If-Match": before.tag,
        },
        body: JSON.stringify(body),
      });
      const problem = (await response.json()) as {
        code: string;
        errors: { location: string[]; code: string }[];
      };
      expect([response.status, problem.code], JSON.stringify(body)).toEqual([
        422,
        "validation_failed",
      ]);
      expect(problem.errors.map((entry) => [entry.location, entry.code])).toEqual([
        [["body", field], code],
      ]);
    }

    expect(await read(account.cookie)).toEqual(before);
    const longest = await change(account.cookie, { display_name: "a".repeat(100) }, before.tag);
    expect(longest.response?.status).toBe(200);
  });
});
