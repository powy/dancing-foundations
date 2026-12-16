import { expect, test } from "@playwright/test";
import { newAddress, signUp } from "./support/account";

// One path through the pages of items (C03): create an item with the form, find it in the list,
// edit it with the version the form read, and see a second tab's stale edit refused.
test("create an item, find it in the list, edit it, and refuse a stale edit", async ({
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
  const organizationId = page.url().match(/\/o\/([0-9a-f-]{36})\//)?.[1] ?? "";

  await page.getByRole("link", { name: "See the items of this organization" }).click();
  await expect(page.getByText("This organization has no items yet.")).toBeVisible();
  await page.getByRole("link", { name: "New item" }).click();
  await page.getByLabel("Title").fill("Chair");
  await page.getByLabel("Description").fill("Oak");
  await page.getByRole("button", { name: "Create the item" }).click();

  await expect(page.getByRole("button", { name: "Save the item" })).toBeVisible();
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]{36}$/);
  await expect(page.getByLabel("Title")).toHaveValue("Chair");
  const itemUrl = page.url();

  // A second tab reads the same version, then the first one saves.
  const other = await page.context().newPage();
  await other.goto(itemUrl);
  await expect(other.getByLabel("Title")).toHaveValue("Chair");

  await page.getByLabel("Title").fill("Stool");
  await page.getByRole("button", { name: "Save the item" }).click();
  await expect(page.getByRole("status")).toContainText("The item was saved.");

  await other.getByLabel("Title").fill("Bench");
  await other.getByRole("button", { name: "Save the item" }).click();
  await expect(other.getByRole("alert")).toContainText("Someone else changed this item");
  await other.getByRole("button", { name: "Reload" }).click();
  await expect(other.getByLabel("Title")).toHaveValue("Stool");

  await page.goto(`/o/${organizationId}/items`);
  await expect(page.getByRole("link", { name: "Stool" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Chair" })).toHaveCount(0);
  expect(problems).toEqual([]);
});
