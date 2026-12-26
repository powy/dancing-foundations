import {
  authEmailChange,
  authEmailChangeComplete,
  authSignInBearer,
  itemsCreate,
  itemsGet,
  organizationCreate,
} from "@app/api-client";
import { describe, expect, it } from "vitest";
import {
  type Account,
  newAddress,
  PHRASE,
  proofHeaders,
  sessionCookieOf,
  signUpAccount,
  sleep,
  tokenInMail,
  tokenOf,
} from "../src/account.js";
import { openApiDocument } from "../src/contract.js";
import { call, proofFor, providerProcess, secondProcess } from "../src/instances.js";
import { applicationAddress } from "../src/wrapper.js";

// The bearer transport (ADR-0107): a session's token sent in the `Authorization` header, by a
// client that is not a browser. The stack turns it on, and off on its second process, which
// shares the database. The lifetimes are those of `contract/conformance.env`: a bearer session
// outlives a cookie one, and using either within five minutes does not extend it.
const COOKIE_IDLE_SECONDS = 30;
const BEARER_IDLE_SECONDS = 45;
const BEARER_ABSOLUTE_SECONDS = 90;
// Well formed, so it is looked for and not found: 32 bytes of zeros.
const UNKNOWN_TOKEN = "A".repeat(43);
// Their `401` is not about a session: a wrong password, or an event whose signature is not the provider's.
const WITHOUT_SESSION = ["auth_sign_in", "auth_sign_in_bearer", "webhooks_receive"];

type Headers = { [name: string]: string };

const bearer = (token: string): Headers => ({ Authorization: `Bearer ${token}` });
const asCookie = (token: string): Headers => ({ Cookie: `__Host-session=${token}` });

async function bearerSignIn(account: Account): Promise<{ token: string; expires_at: string }> {
  const { data, response } = await authSignInBearer({
    body: { email: account.email, password: PHRASE, client_name: "Pixel 9, Android 16" },
    headers: proofHeaders(),
  });
  if (data === undefined) throw new Error(`the bearer sign-in answered ${response?.status}`);
  return data;
}

const bearerToken = async (account: Account): Promise<string> =>
  (await bearerSignIn(account)).token;

const readAccount = (headers: Headers): Promise<Response> =>
  call(applicationAddress(), "/api/account", { headers });

const statusOf = async (headers: Headers): Promise<number> => (await readAccount(headers)).status;

const post = (path: string, headers: Headers): Promise<Response> =>
  call(applicationAddress(), path, {
    method: "POST",
    headers: { ...proofHeaders(), ...headers },
  });

const signInByCookieRoute = (account: Account, headers: Headers): Promise<Response> =>
  call(applicationAddress(), "/api/auth/sign-in", {
    method: "POST",
    headers: { ...proofHeaders(), ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({ email: account.email, password: PHRASE }),
  });

/** Every operation that needs a session: those that declare a `401`, but for the few above. */
const operations = Object.entries(openApiDocument.paths).flatMap(([path, methods]) =>
  Object.entries(methods)
    .filter(([, operation]) => operation.responses["401"] !== undefined)
    .filter(([, operation]) => !WITHOUT_SESSION.includes(operation.operationId))
    .map(([method, { operationId }]) => ({ path, method: method.toUpperCase(), operationId })),
);

/** Call an operation; the provider's routes exist only on a process that has a provider. */
function callOperation({ path, method }: { path: string; method: string }, headers: Headers) {
  const base = path.startsWith("/api/auth/oidc/") ? providerProcess("main") : applicationAddress();
  const hasBody = method !== "GET";
  return call(base, path.replace(/\{[^}]+\}/g, crypto.randomUUID()), {
    method,
    headers: {
      ...proofFor(base),
      ...(hasBody ? { "Content-Type": "application/json" } : {}),
      ...headers,
    },
    ...(hasBody ? { body: JSON.stringify({ password: PHRASE }) } : {}),
  });
}

describe("a request with a bearer token", () => {
  it("CONF-MOBILE-005: every route that needs a session accepts it, for the account it was issued to", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);
    // The one call that ends the session comes last.
    const ending = "auth_sign_out_everywhere";
    const ordered = [
      ...operations.filter(({ operationId }) => operationId !== ending),
      ...operations.filter(({ operationId }) => operationId === ending),
    ];
    expect(ordered.length).toBeGreaterThan(20);

    const read = await readAccount(bearer(token));
    expect(read.status).toBe(200);
    expect(await read.json()).toMatchObject({ id: account.accountId, email: account.email });
    for (const operation of ordered) {
      const answer = await callOperation(operation, bearer(token));

      // Past the session and the checks before routing; what the route then says is its own.
      expect(answer.status, operation.operationId).not.toBe(401);
      expect(answer.status, operation.operationId).toBeLessThan(500);
      if (answer.status >= 400) {
        const { code } = await answer.json();
        expect(code, operation.operationId).toEqual(expect.any(String));
        expect(["csrf_failed", "bad_request"], operation.operationId).not.toContain(code);
      }
    }
    expect(await statusOf(bearer(token))).toBe(401);
  });

  it("CONF-MOBILE-005: it writes and reads in the organization of its account", async () => {
    const account = await signUpAccount();
    const headers = { ...proofHeaders(), ...bearer(await bearerToken(account)) };

    const organization = await organizationCreate({ body: { name: "Acme" }, headers });
    expect(organization.response?.status).toBe(201);
    const inOrganization = { organization_id: organization.data?.id ?? "" };
    const created = await itemsCreate({ path: inOrganization, body: { title: "Chair" }, headers });
    expect(created.response?.status).toBe(201);
    expect(created.data).toMatchObject({ title: "Chair", created_by: account.accountId });
    const read = await itemsGet({
      path: { ...inOrganization, item_id: created.data?.id ?? "" },
      headers,
    });

    expect(read.response?.status).toBe(200);
    expect(read.data).toEqual(created.data);
  });

  it("CONF-MOBILE-006: every route that needs a session refuses an unknown token and names the scheme", async () => {
    for (const operation of operations) {
      const answer = await callOperation(operation, bearer(UNKNOWN_TOKEN));

      expect(answer.status, operation.operationId).toBe(401);
      expect(answer.headers.get("www-authenticate"), operation.operationId).toBe("Bearer");
      const cache = operation.path.startsWith("/api/orgs") ? "private, no-store" : "no-store";
      expect(answer.headers.get("cache-control"), operation.operationId).toBe(cache);
      const text = await answer.text();
      expect(JSON.parse(text).code, operation.operationId).toBe("unauthenticated");
      expect(text).not.toContain(UNKNOWN_TOKEN);
    }
  });

  it("CONF-MOBILE-006: a missing, malformed, unknown, ended or expired token is refused alike", async () => {
    const account = await signUpAccount();
    const ended = await bearerToken(account);
    const expired = await bearerToken(account);
    expect((await post("/api/auth/sign-out", bearer(ended))).status).toBe(204);
    expect(await statusOf(bearer(expired))).toBe(200);
    await sleep((BEARER_IDLE_SECONDS + 2) * 1000);

    const refusals: Headers[] = [
      {},
      { Authorization: `Basic ${expired}` },
      bearer("not a token"),
      bearer(UNKNOWN_TOKEN),
      bearer(ended),
      bearer(expired),
    ];
    const answers = await Promise.all(
      refusals.map(async (headers) => {
        const answer = await readAccount(headers);
        return {
          status: answer.status,
          scheme: answer.headers.get("www-authenticate"),
          cache: answer.headers.get("cache-control"),
          body: { ...(await answer.json()), request_id: undefined },
        };
      }),
    );

    expect(answers[0]).toMatchObject({
      status: 401,
      scheme: "Bearer",
      cache: "no-store",
      body: { code: "unauthenticated" },
    });
    for (const answer of answers) expect(answer).toEqual(answers[0]);
  }, 90_000);

  it("CONF-MOBILE-007: a token is refused on the transport it was not issued for, and ends nothing there", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);
    const cookieToken = tokenOf(account.cookie);

    expect(await statusOf(asCookie(token))).toBe(401);
    expect(await statusOf(bearer(cookieToken))).toBe(401);
    for (const headers of [asCookie(token), bearer(cookieToken)]) {
      expect((await post("/api/auth/sign-out", headers)).status).toBe(204);
      expect((await signInByCookieRoute(account, headers)).status).toBe(200);
    }

    expect(await statusOf(bearer(token))).toBe(200);
    expect(await statusOf({ Cookie: account.cookie })).toBe(200);
  });

  it("CONF-MOBILE-008: a token together with a session cookie is refused, and both sessions go on", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);

    for (const cookie of [account.cookie, "__Host-session=bogus"]) {
      const both = { ...bearer(token), Cookie: cookie };
      for (const answer of [await readAccount(both), await post("/api/auth/sign-out", both)]) {
        expect(answer.status).toBe(400);
        expect((await answer.json()).code).toBe("bad_request");
      }
    }
    expect(await statusOf(bearer(token))).toBe(200);
    expect(await statusOf({ Cookie: account.cookie })).toBe(200);
  });

  it("CONF-MOBILE-009: with bearer sessions off, a token issued while they were on is refused", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);

    const off = await call(secondProcess(), "/api/account", { headers: bearer(token) });

    expect(await statusOf(bearer(token))).toBe(200);
    expect(off.status).toBe(401);
    expect(off.headers.get("www-authenticate")).toBeNull();
  });

  it("CONF-MOBILE-009: with bearer sessions off, a sign-out still ends the session of its token", async () => {
    const token = await bearerToken(await signUpAccount());
    expect(await statusOf(bearer(token))).toBe(200);

    const off = await call(secondProcess(), "/api/auth/sign-out", {
      method: "POST",
      headers: { ...proofFor(secondProcess()), ...bearer(token) },
    });

    expect(off.status).toBe(204);
    expect(await statusOf(bearer(token))).toBe(401);
  });

  it("CONF-MOBILE-010: a sign-out ends the session of the token and no other", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);
    const other = await bearerToken(account);

    expect((await post("/api/auth/sign-out", bearer(token))).status).toBe(204);

    expect(await statusOf(bearer(token))).toBe(401);
    expect(await statusOf(bearer(other))).toBe(200);
    expect(await statusOf({ Cookie: account.cookie })).toBe(200);
  });

  it("CONF-MOBILE-010: a sign-out everywhere ends every session of the account, of both transports", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);
    const other = await bearerToken(account);

    expect((await post("/api/auth/sign-out-everywhere", bearer(token))).status).toBe(204);

    for (const headers of [bearer(token), bearer(other), { Cookie: account.cookie }]) {
      expect(await statusOf(headers)).toBe(401);
    }
  });

  it("CONF-MOBILE-010: a sign-in by the cookie route leaves the session of the token it carries", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);

    expect((await signInByCookieRoute(account, bearer(token))).status).toBe(200);

    expect(await statusOf(bearer(token))).toBe(200);
  });

  it("CONF-MOBILE-011: its session has its own lifetimes, longer here than those of a cookie session", async () => {
    const account = await signUpAccount();
    const cookie = sessionCookieOf(await signInByCookieRoute(account, {}));
    const before = Date.now();
    const { token, expires_at } = await bearerSignIn(account);
    const after = Date.now();

    const lifetime = BEARER_ABSOLUTE_SECONDS * 1000;
    expect(Date.parse(expires_at)).toBeGreaterThanOrEqual(before + lifetime - 1000);
    expect(Date.parse(expires_at)).toBeLessThanOrEqual(after + lifetime + 1000);
    const session = { Cookie: cookie ?? "" };
    expect(await statusOf(session)).toBe(200);
    await sleep((COOKIE_IDLE_SECONDS + 2) * 1000);

    // The end of its own idle lifetime is seen in CONF-MOBILE-006.
    expect(await statusOf(session)).toBe(401);
    expect(await statusOf(bearer(token))).toBe(200);
  }, 90_000);

  it("CONF-MOBILE-012: an email change confirmed with it ends every other session and keeps its own", async () => {
    const account = await signUpAccount();
    const token = await bearerToken(account);
    const address = newAddress();
    const headers = { ...proofHeaders(), ...bearer(token) };

    const asked = await authEmailChange({ body: { email: address }, headers });
    expect(asked.response?.status).toBe(202);
    const link = await tokenInMail(address, "emailChange");
    // Opened once the email is there, so they have not expired: the change ends them.
    const other = await bearerToken(account);
    const cookie = sessionCookieOf(await signInByCookieRoute(account, {})) ?? "";
    expect(await statusOf(bearer(other))).toBe(200);
    expect(await statusOf({ Cookie: cookie })).toBe(200);
    const changed = await authEmailChangeComplete({ body: { token: link }, headers });
    expect(changed.response?.status).toBe(204);

    const read = await readAccount(bearer(token));
    expect(read.status).toBe(200);
    expect(await read.json()).toMatchObject({ id: account.accountId, email: address });
    expect(await statusOf(bearer(other))).toBe(401);
    expect(await statusOf({ Cookie: cookie })).toBe(401);
  }, 60_000);
});
