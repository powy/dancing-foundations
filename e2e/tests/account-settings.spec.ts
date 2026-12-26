import { expect, test } from "@playwright/test";
import { newAddress, signUp } from "./support/account";

// The settings page (C01, C04): reached from the account icon, it saves through the HTTPS proxy
// with the version it read (ADR-0067), and a page opened later shows what was saved.
test("change the account settings from the account icon, and find them again", async ({
  page,
  request,
}) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  await signUp(page, request, newAddress());
  await page.goto("/");
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page).toHaveURL("/account/settings");

  await page.getByLabel("Theme").selectOption({ label: "Dark" });
  await page.getByLabel("Time zone").selectOption("Europe/Paris");
  await page.getByLabel("Send me emails about the product").check();
  // The image is built with English only, so there is no language to choose.
  await expect(page.getByLabel("Language")).toHaveCount(0);
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("status")).toContainText("Your settings are saved.");

  await page.reload();
  await expect(page.getByLabel("Theme")).toHaveValue("dark");
  await expect(page.getByLabel("Time zone")).toHaveValue("Europe/Paris");
  await expect(page.getByLabel("Send me emails about the product")).toBeChecked();
  expect(problems).toEqual([]);
});
