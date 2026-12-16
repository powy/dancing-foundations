import { describe, expect, it } from "vitest";
import { plainFetch, SECURITY_HEADERS } from "../src/http.js";

const FINGERPRINTED_ASSET = /\/assets\/[^"']+-[A-Za-z0-9_-]{8}\.(?:js|css)/;

async function fingerprintedAsset(): Promise<string> {
  const page = await (await plainFetch("/")).text();
  const found = FINGERPRINTED_ASSET.exec(page);
  if (found === null) throw new Error("the page names no fingerprinted file");
  return found[0];
}

describe("the security headers", () => {
  const kinds: [string, string, number][] = [
    ["a page", "/", 200],
    ["a page the frontend routes itself", "/some/page", 200],
    ["an API answer", "/api/config", 200],
    ["a health check", "/healthz", 200],
    ["a missing file", "/assets/missing.js", 404],
    ["an API error", "/api/does-not-exist", 404],
  ];
  for (const [kind, path, status] of kinds) {
    it(`CONF-STATIC-001: ${kind} (${path}) carries the headers of ADR-0099 with their values`, async () => {
      const response = await plainFetch(path);

      expect(response.status).toBe(status);
      for (const [name, value] of Object.entries(SECURITY_HEADERS)) {
        expect(response.headers.get(name), name).toBe(value);
      }
    });
  }

  it("CONF-STATIC-001: a refused method carries them too", async () => {
    const response = await plainFetch("/", { method: "POST" });

    expect(response.status).toBe(405);
    expect(response.headers.get("content-security-policy")).toBe(
      SECURITY_HEADERS["content-security-policy"],
    );
  });
});

describe("serving the built frontend", () => {
  it("CONF-STATIC-002: an unknown page address is the HTML page, to be revalidated", async () => {
    const response = await plainFetch("/an/address/no/route/took");

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(response.headers.get("cache-control")).toBe("no-cache");
  });

  it("CONF-STATIC-003: a fingerprinted file is cached for a year and immutable", async () => {
    const response = await plainFetch(await fingerprintedAsset());

    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("public, max-age=31536000, immutable");
  });

  it("CONF-STATIC-004: a missing file is a real 404, not the page, and is never cached", async () => {
    for (const path of ["/assets/missing-abcd1234.js", "/missing.png"]) {
      const response = await plainFetch(path);

      expect(response.status, path).toBe(404);
      expect(response.headers.get("cache-control"), path).toBe("no-store");
      expect(response.headers.get("content-type"), path).not.toContain("text/html");
    }
  });

  it("CONF-STATIC-005: an unknown address under /api is a not_found problem, not the page", async () => {
    const response = await plainFetch("/api/nothing/here");
    const body = (await response.json()) as { code: string };

    expect(response.status).toBe(404);
    expect(response.headers.get("content-type")).toBe("application/problem+json");
    expect(body.code).toBe("not_found");
  });

  it("CONF-STATIC-006: a method a page address or a health check does not take is a 405 with Allow", async () => {
    for (const [path, method, allow] of [
      ["/some/page", "POST", "GET, HEAD"],
      ["/healthz", "DELETE", "GET"],
      ["/readyz", "PUT", "GET"],
    ] as const) {
      const response = await plainFetch(path, { method });
      const body = (await response.json()) as { code: string };

      expect(response.status, `${method} ${path}`).toBe(405);
      expect(body.code).toBe("method_not_allowed");
      expect(response.headers.get("allow")).toBe(allow);
    }
  });
});
