import { expect, test } from "@playwright/test";
import { newAddress, signUp } from "./support/account";

// The main page of an organization (C01, ADR-0054): the root address leads a signed-in account to
// it, its account icon leads to the profile and to the sign-out, and a visitor stays at the root.
test("reach the main page from the root address, then sign out from its account icon", async ({
  page,
  request,
}) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));

  await page.goto("/");
  await expect(page.getByRole("link", { name: "Create an account" })).toBeVisible();

  await signUp(page, request, newAddress());
  await page.getByRole("link", { name: "home page" }).click();
  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "Personal" })).toBeVisible();

  await page.getByRole("link", { name: "See the items of this organization" }).click();
  await expect(page.getByText("This organization has no items yet.")).toBeVisible();

  await page.goto("/");
  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}$/);
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("link", { name: "Your profile" }).click();
  await expect(page.getByRole("heading", { name: "Your profile" })).toBeVisible();

  await page.getByRole("link", { name: "home page" }).click();
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("link", { name: "Sign out" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("status")).toContainText("You are signed out.");
  await page.getByRole("link", { name: "home page" }).click();
  await expect(page.getByRole("link", { name: "Create an account" })).toBeVisible();
  await expect(page).toHaveURL("/");
  expect(problems).toEqual([]);
});

test("a team organization's settings lead to its main page", async ({ page, request }) => {
  await signUp(page, request, newAddress());
  await page.goto("/o/new");
  await page.getByLabel("Organization name").fill("Acme");
  await page.getByRole("button", { name: "Create the organization" }).click();

  await page.getByRole("link", { name: "Go to the main page of this organization" }).click();

  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "Acme" })).toBeVisible();
  await page.getByRole("link", { name: "Organization settings" }).click();
  await expect(page).toHaveURL(/\/settings$/);
});
