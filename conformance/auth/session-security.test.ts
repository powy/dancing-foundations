import {
  accountGet,
  accountSettingsGet,
  accountSignInMethodsList,
  authPasswordReset,
  authPasswordResetComplete,
  authReauthenticate,
  authSignIn,
  authSignOut,
  authSignOutEverywhere,
  authSignUp,
  authSignUpComplete,
} from "@app/api-client";
import { beforeEach, describe, expect, it } from "vitest";
import {
  newAddress,
  PHRASE,
  proofHeaders,
  sessionCookieOf,
  signInAgain,
  signUpAccount,
  tokenInMail,
  tokenOf,
  waitForMail,
  withSession,
} from "../src/account.js";
import { openApiDocument } from "../src/contract.js";
import { plainFetch } from "../src/http.js";
import { FRESH_WINDOW_TIMEOUT, startInFreshWindow } from "../src/windows.js";

// The part of the security suite of ADR-0046 that HTTP can see (CTR-R28), for a signed-in
// account: the cookie, revocation, rotation, expiry, CSRF on a request that has a session, the
// answers that never tell whether an address has an account, a link used once, and no token in
// any response but the one that issues it. Each case signs up its own account through the email
// of the mail catcher, so no case depends on another. The stack starts the backend from
// `contract/conformance.env`: a cookie session lives 30 seconds from its last use, which with the update interval of
// `CASE-SESSION-002` is 30 seconds from its creation, and 60 in all.
const COOKIE_IDLE_SECONDS = 30;
const COOKIE_ABSOLUTE_SECONDS = 60;
// `APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX` of `conformance.env`, and the default window.
const REAUTHENTICATIONS_PER_ACCOUNT = 3;
const REAUTHENTICATION_WINDOW_SECONDS = 900;

async function readAccount(cookie: string | undefined) {
  return accountGet({ headers: cookie === undefined ? {} : { Cookie: cookie } });
}

function withoutRequestId(error: unknown): unknown {
  return { ...(error as object), request_id: undefined };
}

describe("the session cookie", () => {
  it("CONF-AUTH-016: a completion sets the cookie of the contract and sends no token in its body", async () => {
    const email = newAddress();
    await authSignUp({ body: { email }, headers: proofHeaders() });
    const token = await tokenInMail(email, "signUp");

    const { response, data } = await authSignUpComplete({
      body: { token, password: PHRASE, terms_version: "1" },
      headers: proofHeaders(),
    });

    expect(response?.status).toBe(201);
    const lines = response?.headers.getSetCookie() ?? [];
    expect(lines).toHaveLength(1);
    const [pair, ...attributes] = (lines[0] ?? "").split(/;\s*/);
    expect(pair).toMatch(/^__Host-session=[A-Za-z0-9_-]{43}$/);
    expect(attributes.map((attribute) => attribute.toLowerCase()).sort()).toEqual(
      expect.arrayContaining(["httponly", "path=/", "samesite=lax", "secure"]),
    );
    expect(attributes.some((attribute) => /^domain=/i.test(attribute))).toBe(false);
    const maxAge = Number(/;\s*max-age=(\d+)(;|$)/i.exec(lines[0] ?? "")?.[1]);
    expect(maxAge).toBeGreaterThan(0);
    expect(maxAge).toBeLessThanOrEqual(COOKIE_ABSOLUTE_SECONDS);
    expect(JSON.stringify(data)).not.toContain(tokenOf(pair ?? ""));
    expect(response?.headers.get("cache-control")).toBe("no-store");
  });

  it("CONF-AUTH-016: a sign-in sets the same cookie, and its body is not the token", async () => {
    const account = await signUpAccount();

    const { response, cookie, data } = await signInAgain(account);

    expect(response?.status).toBe(200);
    expect(cookie).toMatch(/^__Host-session=[A-Za-z0-9_-]{43}$/);
    const line = response?.headers.getSetCookie()[0] ?? "";
    expect(line).toMatch(/;\s*HttpOnly/i);
    expect(line).toMatch(/;\s*Secure/i);
    expect(line).toMatch(/;\s*SameSite=Lax/i);
    expect(line).toMatch(/;\s*Path=\//i);
    expect(JSON.stringify(data)).not.toContain(tokenOf(cookie ?? ""));
  });
});

describe("what a session reads", () => {
  it("CONF-AUTH-017: a session reads its own account, and no response but its issue holds its token", async () => {
    const account = await signUpAccount();
    const token = tokenOf(account.cookie);

    const reads = [
      await readAccount(account.cookie),
      await accountSignInMethodsList({ headers: { Cookie: account.cookie } }),
      await accountSettingsGet({ headers: { Cookie: account.cookie } }),
    ];

    for (const { response, data } of reads) {
      expect(response?.status).toBe(200);
      expect(JSON.stringify(data)).not.toContain(token);
      expect([...(response?.headers.entries() ?? [])].join("\n")).not.toContain(token);
      expect(response?.headers.get("set-cookie")).toBeNull();
    }
    const { data } = reads[0] as Awaited<ReturnType<typeof readAccount>>;
    expect(data?.email).toBe(account.email);
    expect(data?.id).toBe(account.accountId);
  });

  it("CONF-AUTH-017: a refusal does not repeat the token it refuses", async () => {
    const stranger = `__Host-session=${"Z".repeat(43)}`;

    const { response, error } = await readAccount(stranger);

    expect(response?.status).toBe(401);
    expect(JSON.stringify(error)).not.toContain("Z".repeat(43));
  });

  it("CONF-AUTH-018: each account reads its own data only", async () => {
    const first = await signUpAccount();
    const second = await signUpAccount();

    const { data: ofFirst } = await readAccount(first.cookie);
    const { data: ofSecond } = await readAccount(second.cookie);

    expect(ofFirst?.email).toBe(first.email);
    expect(ofSecond?.email).toBe(second.email);
    expect(ofFirst?.id).not.toBe(ofSecond?.id);
  });
});

describe("revocation and rotation", () => {
  it("CONF-AUTH-019: a sign-out ends the session on the server, not only in the browser", async () => {
    const account = await signUpAccount();

    const out = await authSignOut({ headers: withSession(account.cookie) });
    const { response, error } = await readAccount(account.cookie);

    expect(out.response?.status).toBe(204);
    expect(response?.status).toBe(401);
    expect((error as unknown as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-AUTH-019: a sign-out everywhere ends every session of the account and no other account's", async () => {
    const account = await signUpAccount();
    const other = await signUpAccount();
    const { cookie: second } = await signInAgain(account);
    expect(second).toBeDefined();

    const out = await authSignOutEverywhere({ headers: withSession(account.cookie) });

    expect(out.response?.status).toBe(204);
    expect((await readAccount(account.cookie)).response?.status).toBe(401);
    expect((await readAccount(second)).response?.status).toBe(401);
    expect((await readAccount(other.cookie)).response?.status).toBe(200);
  });

  it("CONF-AUTH-020: a sign-in ends the session the request carried, so a token never outlives one", async () => {
    const account = await signUpAccount();

    const { response, cookie } = await signInAgain(account, account.cookie);

    expect(response?.status).toBe(200);
    expect(cookie).toBeDefined();
    expect(cookie).not.toBe(account.cookie);
    expect((await readAccount(account.cookie)).response?.status).toBe(401);
    expect((await readAccount(cookie)).response?.status).toBe(200);
  });

  it("CONF-AUTH-020: a sign-in that is refused leaves the session the request carried", async () => {
    const account = await signUpAccount();

    const { response } = await authSignIn({
      body: { email: account.email, password: `${PHRASE}-wrong` },
      headers: withSession(account.cookie),
    });

    expect(response?.status).toBe(401);
    expect((await readAccount(account.cookie)).response?.status).toBe(200);
  });

  it("CONF-AUTH-021: a session is refused once its lifetime has passed, as an unknown one is", async () => {
    const account = await signUpAccount();
    expect((await readAccount(account.cookie)).response?.status).toBe(200);

    await new Promise((resolve) => setTimeout(resolve, (COOKIE_IDLE_SECONDS + 2) * 1000));
    const expired = await readAccount(account.cookie);
    const unknown = await readAccount(`__Host-session=${"Y".repeat(43)}`);

    expect(expired.response?.status).toBe(401);
    expect(withoutRequestId(expired.error)).toEqual(withoutRequestId(unknown.error));
    expect(expired.response?.headers.get("cache-control")).toBe(
      unknown.response?.headers.get("cache-control"),
    );
  }, 60_000);
});

describe("a request that has a session", () => {
  const unsafe = Object.entries(openApiDocument.paths)
    .flatMap(([path, methods]) =>
      Object.keys(methods)
        .filter((method) => !["get", "head", "options"].includes(method))
        .map((method) => ({ path, method: method.toUpperCase() })),
    )
    // A provider's events carry their signature in place of the proof of origin (CONF-HOOKS-002).
    .filter(({ path }) => !path.startsWith("/api/webhooks/"));

  it("CONF-AUTH-022: every route that changes state refuses a session without the proof of origin", async () => {
    const account = await signUpAccount();
    expect(unsafe.length).toBeGreaterThan(0);

    for (const { path, method } of unsafe) {
      const bodyless = await plainFetch(path, {
        method,
        headers: { Cookie: account.cookie, "Content-Type": "application/json" },
        body: "{}",
      });
      const wrongOrigin = await plainFetch(path, {
        method,
        headers: {
          Cookie: account.cookie,
          Origin: "https://attacker.example",
          "X-CSRF-Protection": "1",
          "Content-Type": "application/json",
        },
        body: "{}",
      });

      for (const answer of [bodyless, wrongOrigin]) {
        expect(answer.status, `${method} ${path}`).toBe(403);
        expect(((await answer.json()) as { code: string }).code, `${method} ${path}`).toBe(
          "csrf_failed",
        );
      }
    }
    expect((await readAccount(account.cookie)).response?.status).toBe(200);
  });

  it("CONF-AUTH-023: a session with an Authorization header is refused whatever the proof, and stays valid", async () => {
    const account = await signUpAccount();

    for (const authorization of [
      "Bearer bogus",
      `Bearer ${tokenOf(account.cookie)}`,
      "Basic eDp5",
    ]) {
      const read = await readAccount(account.cookie);
      expect(read.response?.status).toBe(200);

      const withHeader = await plainFetch("/api/account", {
        headers: { Cookie: account.cookie, Authorization: authorization },
      });
      const withoutProof = await plainFetch("/api/auth/sign-out", {
        method: "POST",
        headers: { Cookie: account.cookie, Authorization: authorization },
      });
      const withProof = await plainFetch("/api/auth/sign-out", {
        method: "POST",
        headers: { ...withSession(account.cookie), Authorization: authorization },
      });

      expect(withHeader.status, authorization).toBe(400);
      expect(((await withHeader.json()) as { code: string }).code).toBe("bad_request");
      expect(withoutProof.status, authorization).toBe(400);
      expect(withProof.status, authorization).toBe(400);
    }
    expect((await readAccount(account.cookie)).response?.status).toBe(200);
  });

  it("CONF-AUTH-024: two cookies of the session's name are no session", async () => {
    const account = await signUpAccount();

    const answer = await plainFetch("/api/account", {
      headers: { Cookie: `${account.cookie}; ${account.cookie}` },
    });

    expect(answer.status).toBe(401);
  });
});

describe("re-authentication", () => {
  beforeEach(() => startInFreshWindow(), FRESH_WINDOW_TIMEOUT);

  it("CONF-AUTH-025: a wrong password is refused and the right one accepted, for the session's account", async () => {
    const account = await signUpAccount();

    const wrong = await authReauthenticate({
      body: { password: `${PHRASE}-wrong` },
      headers: withSession(account.cookie),
    });
    const right = await authReauthenticate({
      body: { password: account.password },
      headers: withSession(account.cookie),
    });

    expect(wrong.response?.status).toBe(403);
    expect((wrong.error as unknown as { code: string }).code).toBe("incorrect_password");
    expect(right.response?.status).toBe(204);
    expect(right.response?.headers.get("cache-control")).toBe("no-store");
  });

  it("CONF-AUTH-050: over the limit of the account, even the right password is refused with a delay", async () => {
    const account = await signUpAccount();
    const other = await signUpAccount();
    const again = await signInAgain(account);
    const attempt = (cookie: string, password: string) =>
      authReauthenticate({ body: { password }, headers: withSession(cookie) });

    for (let number = 1; number <= REAUTHENTICATIONS_PER_ACCOUNT; number++) {
      const wrong = await attempt(account.cookie, `${PHRASE}-wrong`);
      expect(wrong.response?.status, `attempt ${number}`).toBe(403);
      expect((wrong.error as unknown as { code: string }).code).toBe("incorrect_password");
    }
    const refused = await attempt(again.cookie ?? "", account.password);

    expect(refused.response?.status).toBe(429);
    expect((refused.error as unknown as { code: string }).code).toBe("too_many_requests");
    expect(refused.response?.headers.get("cache-control")).toBe("no-store");
    const retryAfter = refused.response?.headers.get("retry-after") ?? "";
    expect(retryAfter).toMatch(/^[1-9][0-9]*$/);
    expect(Number(retryAfter)).toBeLessThanOrEqual(REAUTHENTICATION_WINDOW_SECONDS);
    expect((await readAccount(account.cookie)).response?.status).toBe(200);
    expect((await attempt(other.cookie, other.password)).response?.status).toBe(204);
  });
});

describe("answers that never tell whether an address has an account", () => {
  it("CONF-AUTH-026: a sign-in answers alike for a wrong password and for an unknown address", async () => {
    const known = await signUpAccount();

    const wrong = await authSignIn({
      body: { email: known.email, password: `${PHRASE}-wrong` },
      headers: proofHeaders(),
    });
    const unknown = await authSignIn({
      body: { email: newAddress(), password: `${PHRASE}-wrong` },
      headers: proofHeaders(),
    });

    expect(wrong.response?.status).toBe(401);
    expect(unknown.response?.status).toBe(401);
    expect(withoutRequestId(wrong.error)).toEqual(withoutRequestId(unknown.error));
    for (const name of ["cache-control", "content-type", "set-cookie", "www-authenticate"]) {
      expect(wrong.response?.headers.get(name), name).toBe(unknown.response?.headers.get(name));
    }
  });

  it("CONF-AUTH-026: a sign-up request and a reset request answer alike for a known address", async () => {
    const known = await signUpAccount();

    const signUps = [
      await authSignUp({ body: { email: known.email }, headers: proofHeaders() }),
      await authSignUp({ body: { email: newAddress() }, headers: proofHeaders() }),
    ];
    const resets = [
      await authPasswordReset({ body: { email: known.email }, headers: proofHeaders() }),
      await authPasswordReset({ body: { email: newAddress() }, headers: proofHeaders() }),
    ];

    for (const pair of [signUps, resets]) {
      const [first, second] = pair as [(typeof signUps)[number], (typeof signUps)[number]];
      expect(first.response?.status).toBe(202);
      expect(second.response?.status).toBe(202);
      expect(await first.response?.clone().text()).toBe(await second.response?.clone().text());
      for (const name of ["cache-control", "content-type", "set-cookie"]) {
        expect(first.response?.headers.get(name), name).toBe(second.response?.headers.get(name));
      }
    }
    // The known address gets its mail (the account exists, the reset link), the answer did not say so.
    await waitForMail(known.email, 3);
  });
});

describe("a link is used once", () => {
  const concurrency = 5;

  it("CONF-AUTH-027: a sign-up link completed at once by several requests makes one account", async () => {
    const email = newAddress();
    await authSignUp({ body: { email }, headers: proofHeaders() });
    const token = await tokenInMail(email, "signUp");

    const answers = await Promise.all(
      Array.from({ length: concurrency }, () =>
        authSignUpComplete({
          body: { token, password: PHRASE, terms_version: "1" },
          headers: proofHeaders(),
        }),
      ),
    );

    const statuses = answers.map(({ response }) => response?.status).sort();
    expect(statuses.filter((status) => status === 201)).toHaveLength(1);
    expect(statuses.filter((status) => status !== 201 && status !== undefined)).toHaveLength(
      concurrency - 1,
    );
    for (const { response, error } of answers) {
      if (response?.status === 201) continue;
      expect([400, 409]).toContain(response?.status);
      expect(["invalid_link", "conflict"]).toContain((error as unknown as { code: string }).code);
      expect(response?.headers.get("set-cookie")).toBeNull();
    }
    const again = await authSignUpComplete({
      body: { token, password: PHRASE, terms_version: "1" },
      headers: proofHeaders(),
    });
    expect(again.response?.status).toBe(400);
  });

  it("CONF-AUTH-028: a reset link used at once by several requests changes the password once, ends every session and starts none", async () => {
    const account = await signUpAccount();
    const { cookie: second } = await signInAgain(account);
    expect(second).toBeDefined();
    // Both sessions work before the reset, so a 401 after it is the reset's doing, not expiry.
    expect((await readAccount(account.cookie)).response?.status).toBe(200);
    expect((await readAccount(second)).response?.status).toBe(200);
    // This case makes 3 sign-ins for one address: the pair limit (3) is spent.
    await authPasswordReset({ body: { email: account.email }, headers: proofHeaders() });
    const token = await tokenInMail(account.email, "passwordReset");
    const fresh = `${PHRASE}-after-reset`;

    const answers = await Promise.all(
      Array.from({ length: concurrency }, () =>
        authPasswordResetComplete({ body: { token, password: fresh }, headers: proofHeaders() }),
      ),
    );

    expect(answers.filter(({ response }) => response?.status === 204)).toHaveLength(1);
    for (const { response } of answers) expect(response?.headers.get("set-cookie")).toBeNull();
    expect((await readAccount(account.cookie)).response?.status).toBe(401);
    expect((await readAccount(second)).response?.status).toBe(401);
    const old = await signInAgain(account);
    const renewed = await signInAgain({ ...account, password: fresh });
    expect(old.response?.status).toBe(401);
    expect(renewed.response?.status).toBe(200);
    expect(sessionCookieOf(renewed.response)).toBeDefined();
  });
});
