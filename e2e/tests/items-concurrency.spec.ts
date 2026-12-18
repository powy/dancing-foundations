import { expect, test } from "@playwright/test";
import { newAddress, signUp } from "./support/account";

// An item is edited with the `ETag` it was read with, sent back in `If-Match` (ADR-0067), through
// the HTTPS proxy, which may compress a response and weaken its tag (`W/"1"`): the update still
// goes through, and a second one from the same version is refused.
test("an item is edited with the ETag the proxy passes, and a stale one is refused", async ({
  page,
  request,
}) => {
  await signUp(page, request, newAddress());
  await page.goto("/o/new");
  await page.getByLabel("Organization name").fill("Acme");
  await page.getByRole("button", { name: "Create the organization" }).click();
  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}\/settings$/);
  const organizationId = page.url().match(/\/o\/([0-9a-f-]{36})\//)?.[1] ?? "";

  // The browser's own `fetch`, on the page's origin, with its session cookie and compression.
  const outcome = await page.evaluate(async (organization: string) => {
    const base = `/api/orgs/${organization}/items`;
    const json = {
      "Content-Type": "application/json",
      "X-CSRF-Protection": "1",
    };
    const created = await fetch(base, {
      method: "POST",
      headers: json,
      body: JSON.stringify({ title: "Chair", description: "x".repeat(2000) }),
    });
    const item = (await created.json()) as { id: string };
    const read = await fetch(`${base}/${item.id}`);
    const etag = read.headers.get("etag") ?? "";
    const edit = (title: string) =>
      fetch(`${base}/${item.id}`, {
        method: "PATCH",
        headers: { ...json, "If-Match": etag },
        body: JSON.stringify({ title }),
      });
    const first = await edit("Stool");
    const second = await edit("Bench");
    return { etag, first: first.status, second: second.status };
  }, organizationId);

  expect(outcome.etag).toMatch(/^(W\/)?"1"$/);
  expect(outcome.first).toBe(200);
  expect(outcome.second).toBe(412);
});
