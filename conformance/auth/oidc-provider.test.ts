import { describe, expect, it } from "vitest";
import { signInAgain, signUpAccount } from "../src/account.js";
import {
  call,
  type ProviderProcess,
  proofFor,
  providerAddress,
  providerProcess,
} from "../src/instances.js";

// Sign-in through an identity provider, against the mock provider of `infra/oidc/` (ADR-0017,
// CTR-R28). A process of the application holds one provider, so the stack runs one per issuer of
// the mock. The provider answers without a login page: the browser's part is played by hand, a
// request to the address the application gives, then the return to the application with the
// `code` and `state` the provider sends back. No account is linked to the provider's subjects, so
// no return signs anybody in; what a client can tell about such a return is what is proved here. What
// only an account that holds the subject would show (the session of an accepted return, the
// account found by issuer and subject alone) is in `CASE-AUTH-020` to `CASE-AUTH-022`.
const BINDING = "__Host-oidc";

type Started = { base: string; authorizationUrl: URL; binding: string };

function origin(base: string): string {
  return new URL(base).origin;
}

// The provider has no health check: wait for the discovery document of the issuer, as a person's
// browser would be refused before it.
async function providerIsUp(provider: ProviderProcess): Promise<void> {
  const deadline = Date.now() + 15_000;
  const address = `${providerAddress()}/${provider}/.well-known/openid-configuration`;
  while (Date.now() < deadline) {
    if ((await fetch(address).catch(() => undefined))?.ok) return;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`no discovery document at ${address}`);
}

async function start(provider: ProviderProcess = "main"): Promise<Started> {
  const base = providerProcess(provider);
  await providerIsUp(provider);
  const response = await call(base, "/api/auth/oidc/sign-in", {
    method: "POST",
    headers: proofFor(base),
  });
  expect(response.status).toBe(200);
  const cookie = response.headers
    .getSetCookie()
    .find((line) => line.startsWith(`${BINDING}=`) && !/Max-Age=0/i.test(line));
  expect(cookie, "the binding cookie").toBeDefined();
  const body = (await response.json()) as { authorization_url: string };
  return {
    base,
    authorizationUrl: new URL(body.authorization_url),
    binding: (cookie as string).slice(0, (cookie as string).indexOf(";")),
  };
}

/** The browser goes to the provider, which sends it back: the query of the return. */
async function atProvider(started: Started): Promise<string> {
  const response = await fetch(started.authorizationUrl, { redirect: "manual" });
  expect(response.status).toBe(302);
  const returned = new URL(response.headers.get("location") as string);
  expect(returned.origin + returned.pathname).toBe(
    `${origin(started.base)}/api/auth/oidc/callback`,
  );
  return returned.search;
}

function giveBack(base: string, query: string, cookie?: string): Promise<Response> {
  return call(base, `/api/auth/oidc/callback${query}`, {
    headers: cookie === undefined ? {} : { Cookie: cookie },
  });
}

function sessionCookies(response: Response): string[] {
  return response.headers.getSetCookie().filter((line) => line.startsWith("__Host-session="));
}

function bindingCleared(response: Response): boolean {
  return response.headers
    .getSetCookie()
    .some((line) => line.startsWith(`${BINDING}=`) && /Max-Age=0/i.test(line));
}

/** A refused return is a redirect to the sign-in page, with no session and no reason. */
function expectRefused(response: Response, base: string): void {
  expect(response.status).toBe(302);
  expect(response.headers.get("location")).toBe(`${origin(base)}/sign-in?error=oidc`);
  expect(response.headers.get("cache-control")).toBe("no-store");
  expect(sessionCookies(response)).toEqual([]);
}

describe("starting a sign-in through the provider", () => {
  it("CONF-AUTH-045: answers the provider's address with a binding cookie, and each start is its own", async () => {
    const first = await start();
    const second = await start();

    const asked = first.authorizationUrl.searchParams;
    expect(`${first.authorizationUrl.origin}${first.authorizationUrl.pathname}`).toBe(
      `${providerAddress()}/main/authorize`,
    );
    expect(asked.get("response_type")).toBe("code");
    expect(asked.get("code_challenge_method")).toBe("S256");
    expect(asked.get("scope")?.split(/\s+/).sort()).toEqual(["email", "openid"]);
    expect(asked.get("redirect_uri")).toBe(`${origin(first.base)}/api/auth/oidc/callback`);
    for (const name of ["state", "nonce", "code_challenge"]) {
      expect(asked.get(name), name).toBeTruthy();
      expect(asked.get(name), name).not.toBe(second.authorizationUrl.searchParams.get(name));
    }
    expect(asked.has("prompt")).toBe(false);
    expect(first.binding).not.toBe(second.binding);

    const response = await call(first.base, "/api/auth/oidc/sign-in", {
      method: "POST",
      headers: proofFor(first.base),
    });
    const cookie = response.headers.getSetCookie().find((line) => line.startsWith(BINDING)) ?? "";
    expect(cookie).toMatch(/; Path=\//);
    expect(cookie).toMatch(/; HttpOnly/);
    expect(cookie).toMatch(/; Secure/);
    expect(cookie).toMatch(/; SameSite=Lax/i);
    expect(cookie).not.toMatch(/Domain=/i);
    expect(response.headers.get("cache-control")).toBe("no-store");
  });

  it("CONF-AUTH-046: refuses a start that is not from the application's own origin, and a re-authentication with no session", async () => {
    const base = providerProcess("main");

    const forged = await call(base, "/api/auth/oidc/sign-in", { method: "POST" });
    const reauthentication = await call(base, "/api/auth/oidc/reauthenticate", {
      method: "POST",
      headers: proofFor(base),
    });

    expect(forged.status).toBe(403);
    expect((await forged.json()).code).toBe("csrf_failed");
    expect(forged.headers.getSetCookie()).toEqual([]);
    expect(reauthentication.status).toBe(401);
    expect((await reauthentication.json()).code).toBe("unauthenticated");
    expect(reauthentication.headers.get("cache-control")).toBe("no-store");
    expect(reauthentication.headers.getSetCookie()).toEqual([]);
  });
});

describe("the return from the provider", () => {
  it("CONF-AUTH-047: of a subject no account holds, signs nobody in and asks to check the email, even when an account has the announced address", async () => {
    // The provider announces `ada@example.org` as verified: an account that has that address must
    // not be entered through it, so the account is made first, and seen to work before and after.
    const ada = await signUpAccount("ada@example.org");
    expect((await signInAgain(ada)).response?.status).toBe(200);
    const started = await start();
    const query = await atProvider(started);

    const response = await giveBack(started.base, query, started.binding);

    expect(response.status).toBe(302);
    expect(response.headers.get("location")).toBe(
      `${origin(started.base)}/sign-in?oidc=check-email`,
    );
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(sessionCookies(response)).toEqual([]);
    expect(bindingCleared(response)).toBe(true);
    expect(await response.text()).toBe("");
    expect((await signInAgain(ada)).response?.status).toBe(200);
  });

  it("CONF-AUTH-048: refuses a return that does not come from the browser that started it, and leaves the exchange for that browser", async () => {
    const started = await start();
    const other = await start();
    const query = await atProvider(started);

    const without = await giveBack(started.base, query);
    const another = await giveBack(started.base, query, other.binding);

    for (const response of [without, another]) {
      expectRefused(response, started.base);
      // Nothing was consumed: the binding is not cleared, and the browser's own return still works.
      expect(bindingCleared(response)).toBe(false);
    }
    const own = await giveBack(started.base, query, started.binding);
    expect(bindingCleared(own)).toBe(true);
  });

  it("CONF-AUTH-048: refuses a return whose state is unknown, absent or not ours, and a return of a used exchange", async () => {
    const started = await start();
    const query = await atProvider(started);
    const forged = new URLSearchParams({ code: "a-code", state: "A".repeat(43) }).toString();
    const noState = new URLSearchParams({ code: "a-code" }).toString();
    const tooLong = new URLSearchParams({ code: "a-code", state: "A".repeat(65) }).toString();

    for (const returned of [forged, noState, tooLong]) {
      const response = await giveBack(started.base, `?${returned}`, started.binding);
      expectRefused(response, started.base);
      expect(bindingCleared(response), returned).toBe(false);
    }
    const used = await giveBack(started.base, query, started.binding);
    expect(bindingCleared(used)).toBe(true);
    const replayed = await giveBack(started.base, query, started.binding);
    expectRefused(replayed, started.base);
    expect(bindingCleared(replayed)).toBe(false);
  });

  it("CONF-AUTH-048: refuses a return the provider made an error of, and uses the exchange up", async () => {
    const started = await start();
    const state = started.authorizationUrl.searchParams.get("state") as string;
    const query = new URLSearchParams({ error: "access_denied", state }).toString();

    const response = await giveBack(started.base, `?${query}`, started.binding);

    expectRefused(response, started.base);
    expect(bindingCleared(response)).toBe(true);
  });

  for (const provider of ["wrong-audience", "wrong-issuer", "expired"] as const) {
    it(`CONF-AUTH-049: refuses an identity token that is ${provider.replace("-", " ")}, as it refuses any other return`, async () => {
      const started = await start(provider);
      const query = await atProvider(started);

      const response = await giveBack(started.base, query, started.binding);

      expectRefused(response, started.base);
      expect(bindingCleared(response)).toBe(true);
      expect(await response.text()).toBe("");
    });
  }
});
