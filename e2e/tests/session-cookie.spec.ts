import { expect, test } from "@playwright/test";
import { newAddress, signIn, signOut, signUp } from "./support/account";

// The cookie test of ADR-0082, in Chromium, Firefox and WebKit, against the production image
// behind the HTTPS proxy (ADR-0018, ADR-0034).

const CSRF_HEADER = "X-CSRF-Protection";

test.describe("the CSRF contract, in a real browser", () => {
  // A browser sets `Origin` itself on a request that can change state, and the application
  // compares it with the address the proxy forwards: this is the first behavior that reads the
  // forwarded HTTPS scheme (ADR-0101).
  async function post(
    page: import("@playwright/test").Page,
    headers: Record<string, string>,
  ): Promise<{ status: number; code: string }> {
    await page.goto("/health");
    return page.evaluate(async (extra) => {
      const response = await fetch("/api/config", { method: "POST", headers: extra });
      const body = (await response.json()) as { code: string };
      return { status: response.status, code: body.code };
    }, headers);
  }

  test("a same-origin request without the custom header is refused", async ({ page }) => {
    expect(await post(page, {})).toEqual({ status: 403, code: "csrf_failed" });
  });

  test("a same-origin request with the custom header reaches routing", async ({ page }) => {
    expect(await post(page, { [CSRF_HEADER]: "1" })).toEqual({
      status: 404,
      code: "not_found",
    });
  });
});

// Signing up and signing in set the cookie through the real pages. No route reads a session yet,
// so "it authenticates the next request" is proved by the backend's tests; this one shows what
// the browser stores and that signing out removes it.
test.describe("the production session cookie", () => {
  test("sign up and sign in, the browser stores `__Host-session`, sign-out removes it", async ({
    page,
    context,
    request,
  }) => {
    const address = newAddress();
    const sessionCookie = async () =>
      (await context.cookies()).find((cookie) => cookie.name === "__Host-session");

    await signUp(page, request, address);
    await signOut(page);
    expect(await sessionCookie()).toBeUndefined();
    await signIn(page, address);
    const session = await sessionCookie();

    // The response set: `Secure`, `HttpOnly`, `Path=/`, no `Domain` (a host-only cookie) and `SameSite=Lax`.
    expect(session).toBeDefined();
    expect(session?.secure).toBe(true);
    expect(session?.httpOnly).toBe(true);
    expect(session?.path).toBe("/");
    expect(session?.domain).toBe("localhost");
    expect(session?.sameSite).toBe("Lax");
    await page.reload();
    expect(await sessionCookie()).toBeDefined();

    await signOut(page);
    expect(await sessionCookie()).toBeUndefined();
  });
});
