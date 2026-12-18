import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { newAddress, signUp } from "./support/account";

// One path through the attachments of an item (ADR-0055, C03): attach a file on the item's page,
// download it and get the same bytes back, then remove it.
const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

test("attach a file to an item, download the same bytes, and remove it", async ({
  page,
  request,
}) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  await signUp(page, request, newAddress());
  await page.goto("/o/new");
  await page.getByLabel("Organization name").fill("Acme");
  await page.getByRole("button", { name: "Create the organization" }).click();
  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}\/settings$/);
  await page.getByRole("link", { name: "See the items of this organization" }).click();
  await page.getByRole("link", { name: "New item" }).click();
  await page.getByLabel("Title").fill("Chair");
  await page.getByRole("button", { name: "Create the item" }).click();
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]{36}$/);
  await expect(page.getByText("This item has no attachments.")).toBeVisible();

  const bytes = Buffer.concat([Buffer.from(PNG_SIGNATURE), Buffer.alloc(2048, 7)]);
  await page.getByLabel("Attach a file").setInputFiles({
    name: "plan.png",
    mimeType: "image/png",
    buffer: bytes,
  });
  await expect(page.getByText("The file was attached.")).toBeVisible();
  await expect(page.getByText("plan.png")).toBeVisible();

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download plan.png" }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe("plan.png");
  const saved = await download.path();
  expect(await readFile(saved)).toEqual(bytes);

  await page.getByRole("button", { name: "Remove plan.png" }).click();
  await expect(page.getByText("This item has no attachments.")).toBeVisible();
  expect(problems).toEqual([]);
});
