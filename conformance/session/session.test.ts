import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// The checks before routing, on every address under `/api` (ADR-0018). `/api/config` answers GET
// only, so a request that passes the checks and has another method is answered `404`
// (`not_found`) by routing, and one that does not is answered `403` by the checks: the two are
// told apart without a route that changes state.
const CSRF_HEADER = "X-CSRF-Protection";
const COOKIE = "__Host-session";

function ownOrigin(): string {
  return new URL(applicationAddress()).origin;
}

async function problemCode(response: Response): Promise<unknown> {
  expect(response.headers.get("content-type")).toContain("application/problem+json");
  return ((await response.json()) as { code: unknown }).code;
}

describe("CSRF and the one transport", () => {
  const unsafe = ["POST", "PUT", "PATCH", "DELETE"];

  for (const method of unsafe) {
    it(`CONF-SESSION-001: ${method} with a cookie and no Origin is refused, for a route that exists and for one that does not`, async () => {
      for (const path of ["/api/config", "/api/nothing-here"]) {
        for (const cookie of [`${COOKIE}=anything`, "other=anything"]) {
          const headers = { Cookie: cookie, [CSRF_HEADER]: "1" };
          const response = await plainFetch(path, { method, headers });

          expect(response.status, cookie).toBe(403);
          expect(await problemCode(response)).toBe("csrf_failed");
        }
      }
    });
  }

  it("CONF-SESSION-001: an Origin that is another site, another scheme, another port or null is refused", async () => {
    const origins = [
      "https://evil.example",
      ownOrigin().replace("https:", "http:"),
      `${ownOrigin()}:8443`,
      `${ownOrigin()}.evil.example`,
      "null",
    ];
    for (const origin of origins) {
      const response = await plainFetch("/api/config", {
        method: "POST",
        headers: { Origin: origin, [CSRF_HEADER]: "1" },
      });

      expect(response.status, origin).toBe(403);
      expect(await problemCode(response)).toBe("csrf_failed");
    }
  });

  it("CONF-SESSION-002: the right Origin without the custom header, or with another value, is refused", async () => {
    for (const headers of [{ Origin: ownOrigin() }, { Origin: ownOrigin(), [CSRF_HEADER]: "0" }]) {
      const response = await plainFetch("/api/config", { method: "POST", headers });

      expect(response.status).toBe(403);
      expect(await problemCode(response)).toBe("csrf_failed");
    }
  });

  it("CONF-SESSION-003: the right Origin and the header reach routing, which answers for the method", async () => {
    const response = await plainFetch("/api/config", {
      method: "POST",
      headers: { Origin: ownOrigin(), [CSRF_HEADER]: "1" },
    });

    expect(response.status).toBe(404);
    expect(await problemCode(response)).toBe("not_found");
  });

  it("CONF-SESSION-004: GET and OPTIONS need neither the Origin nor the header", async () => {
    expect((await plainFetch("/api/config")).status).toBe(200);
    for (const method of ["HEAD", "OPTIONS"]) {
      expect((await plainFetch("/api/config", { method })).status).not.toBe(403);
    }
  });

  it("CONF-SESSION-005: a session cookie with an Authorization header is refused, on a safe method and with every proof", async () => {
    const credentials = { Authorization: "Bearer bogus", Cookie: `${COOKIE}=anything` };
    const proof = { Origin: ownOrigin(), [CSRF_HEADER]: "1" };

    for (const [method, headers] of [
      ["GET", credentials],
      ["POST", { ...credentials, ...proof }],
    ] as const) {
      const response = await plainFetch("/api/config", { method, headers });

      expect(response.status).toBe(400);
      expect(await problemCode(response)).toBe("bad_request");
    }
  });

  it("CONF-SESSION-005: a bogus Authorization header alone does not skip the CSRF check", async () => {
    const response = await plainFetch("/api/config", {
      method: "POST",
      headers: { Authorization: "Bearer bogus" },
    });

    expect(response.status).toBe(403);
    expect(await problemCode(response)).toBe("csrf_failed");
  });
});
