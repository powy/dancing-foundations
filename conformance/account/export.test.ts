import { accountExportDownload, accountExportGet, accountExportRequest } from "@app/api-client";
import { describe, expect, it } from "vitest";
import { signUpAccount, withSession } from "../src/account.js";
import { plainFetch } from "../src/http.js";

// The data export of an account (C08, ADR-0052, ADR-0079). What the archive holds, the refusal
// once access is revoked, the expiry and the size limit need the task and the clock: they are
// `CASE-AUTH-033` to `CASE-AUTH-037`.
const SECOND = 1000;

async function sleep(milliseconds: number): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, milliseconds));
}

/** Wait for the worker to make the export ready: the answer of the status route, as a person's page polls it. */
async function readyExport(cookie: string) {
  const deadline = Date.now() + 30 * SECOND;
  while (Date.now() < deadline) {
    const { data } = await accountExportGet({ headers: withSession(cookie) });
    if (data?.state === "ready") return data;
    await sleep(250);
  }
  throw new Error("the export did not become ready in 30 seconds");
}

describe("the data export routes", () => {
  it("CONF-AUTH-030: answer 401 unauthenticated, no-store, when the request has no session", async () => {
    const answers = await Promise.all([
      accountExportRequest({ headers: withSession("") }),
      accountExportGet(),
      accountExportDownload(),
    ]);

    for (const { response, error } of answers) {
      expect(response?.status).toBe(401);
      expect(response?.headers.get("cache-control")).toBe("no-store");
      expect((error as { code: string }).code).toBe("unauthenticated");
    }
  });

  it("CONF-AUTH-031: generates the archive of the account, and offers it as a ZIP download", async () => {
    const account = await signUpAccount();
    const before = await accountExportGet({ headers: withSession(account.cookie) });
    const beforeDownload = await accountExportDownload({ headers: withSession(account.cookie) });
    expect(before.response?.status).toBe(404);
    expect(beforeDownload.response?.status).toBe(404);

    const asked = await accountExportRequest({ headers: withSession(account.cookie) });
    expect(asked.response?.status).toBe(202);
    expect(asked.response?.headers.get("cache-control")).toBe("no-store");
    expect(asked.data?.state).toBe("generating");

    const ready = await readyExport(account.cookie);
    expect(ready.expires_at).toBeTruthy();
    const sevenDays = 7 * 24 * 3600 * SECOND;
    const lifetime = Date.parse(ready.expires_at ?? "") - Date.parse(ready.requested_at);
    expect(lifetime).toBeGreaterThan(sevenDays - 60 * SECOND);
    expect(lifetime).toBeLessThan(sevenDays + 60 * SECOND);

    const downloaded = await plainFetch("/api/account/export/download", {
      headers: withSession(account.cookie),
    });
    expect(downloaded.status).toBe(200);
    expect(downloaded.headers.get("content-type")).toBe("application/zip");
    expect(downloaded.headers.get("content-disposition")).toMatch(/^attachment;/);
    expect(downloaded.headers.get("cache-control")).toBe("no-store");
    const bytes = new Uint8Array(await downloaded.arrayBuffer());
    expect(Array.from(bytes.slice(0, 2))).toEqual([0x50, 0x4b]);
    // A ZIP lists its entries' names in the clear, in its central directory.
    expect(new TextDecoder("latin1").decode(bytes)).toContain("data.json");
  });

  it("CONF-AUTH-032: keeps one account's export from every other account", async () => {
    const owner = await signUpAccount();
    const other = await signUpAccount();
    await accountExportRequest({ headers: withSession(owner.cookie) });
    await readyExport(owner.cookie);

    const status = await accountExportGet({ headers: withSession(other.cookie) });
    const download = await accountExportDownload({ headers: withSession(other.cookie) });

    expect(status.response?.status).toBe(404);
    expect(download.response?.status).toBe(404);
    // The other account asking for its own export leaves the first one as it was.
    const asked = await accountExportRequest({ headers: withSession(other.cookie) });
    expect(asked.response?.status).toBe(202);
    expect((await accountExportGet({ headers: withSession(owner.cookie) })).data?.state).toBe(
      "ready",
    );
  });
});
