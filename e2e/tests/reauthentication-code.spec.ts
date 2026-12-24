import { expect, test } from "@playwright/test";
import { codeInMail, signUpThroughProvider } from "./support/provider";

// An account made through an identity provider has no password: it proves who it is with the code
// sent to its address (ADR-0070, point 1), here before deleting itself.
test("an account made through a provider deletes itself with the code read in its email", async ({
  page,
  request,
}) => {
  const account = await signUpThroughProvider(page, request);

  await page.goto(`${account.baseUrl}/account/profile`);
  const form = page
    .locator("form")
    .filter({ has: page.getByRole("button", { name: "Delete my account" }) });
  await form.getByRole("button", { name: "Send me a code" }).click();
  await expect(form.getByRole("status")).toContainText("A code is on its way");
  await expect(form.getByLabel(/password/i)).toHaveCount(0);
  const code = await codeInMail(request, account.address);

  // Another code is refused, and the account stays.
  const wrongCode = code === "00000000" ? "00000001" : "00000000";
  await form.getByLabel("Code from the email").fill(wrongCode);
  await form.getByRole("button", { name: "Delete my account" }).click();
  await expect(form.getByRole("alert")).toContainText("This code is wrong or has expired.");

  await form.getByLabel("Code from the email").fill(code);
  await form.getByRole("button", { name: "Delete my account" }).click();
  await expect(page.getByRole("status")).toContainText("is being deleted");
});
