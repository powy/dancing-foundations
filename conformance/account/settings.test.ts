import { accountSettingsGet, accountSettingsUpdate } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// Account settings (C04, ADR-0016, ADR-0067). A session needs an account, which needs a link in an
// email, and this stack has no mail server: what is proved here is what a client sees without a
// session. The other side is in `CASE-CONC-001` to `CASE-CONC-003`.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };

describe("GET and PATCH /api/account/settings", () => {
  it("CONF-CONC-001: reading answers 401 unauthenticated, no-store, with no session", async () => {
    const { response, error } = await accountSettingsGet();

    expect(response?.status).toBe(401);
    expect(response?.headers.get("cache-control")).toBe("no-store");
    expect((error as { code: string }).code).toBe("unauthenticated");
  });

  it("CONF-CONC-001: changing answers 401 before its body is validated, for a session token that is unknown", async () => {
    const answers = [];
    for (const cookie of [undefined, "session=not-a-token", `session=${"A".repeat(43)}`]) {
      const response = await plainFetch("/api/account/settings", {
        method: "PATCH",
        headers: {
          ...proof,
          "Content-Type": "application/json",
          "If-Match": '"1"',
          ...(cookie === undefined ? {} : { Cookie: cookie }),
        },
        body: JSON.stringify({ not_a_setting: true }),
      });
      answers.push([
        response.status,
        response.headers.get("cache-control"),
        ((await response.json()) as { code: string }).code,
      ]);
    }

    expect(answers).toEqual(Array(3).fill([401, "no-store", "unauthenticated"]));
  });

  it("CONF-CONC-001: refuses a change without the CSRF proof", async () => {
    const { response, error } = await accountSettingsUpdate({
      headers: { "If-Match": '"1"' },
      body: { theme: "dark" },
    });

    expect(response?.status).toBe(403);
    expect((error as { code: string }).code).toBe("csrf_failed");
  });
});
