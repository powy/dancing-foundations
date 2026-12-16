import { expect, test } from "@playwright/test";
import { newAddress, signUp } from "./support/account";

// Creating an organization and renaming it on its general page (C11): the pages read and change
// it through the API, behind the HTTPS proxy, with a name that survives a reload.
test("create an organization, rename it on its general page, and find the name again", async ({
  page,
  request,
}) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  await signUp(page, request, newAddress());

  await page.goto("/o/new");
  await page.getByLabel("Organization name").fill("Acme");
  await page.getByRole("button", { name: "Create the organization" }).click();

  await expect(page.getByRole("heading", { name: "Organization settings" })).toBeVisible();
  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}\/settings$/);
  await expect(page.getByText("Your role: owner")).toBeVisible();
  await expect(page.getByLabel("Organization name")).toHaveValue("Acme");

  await page.getByLabel("Organization name").fill("Acme Corp");
  await page.getByRole("button", { name: "Save the name" }).click();
  await expect(page.getByRole("status")).toContainText("The name was saved.");

  await page.reload();
  await expect(page.getByLabel("Organization name")).toHaveValue("Acme Corp");
  expect(problems).toEqual([]);
});
