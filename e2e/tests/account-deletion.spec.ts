import { expect, test } from "@playwright/test";
import { newAddress, PHRASE, signUp } from "./support/account";

const MAIL_URL = process.env.MAILPIT_URL ?? "http://mailpit:8025";

// Deleting an account (C08, ADR-0072): the account is blocked at once, so the password signs
// nobody in, and the worker completes the deletion and tells the address the account had.
test("delete the account from the profile page: blocked at once, confirmed by email once done", async ({
  page,
  request,
}) => {
  const address = newAddress();
  await signUp(page, request, address);

  await page.goto("/account/profile");
  await page.getByLabel("Your password, to confirm the deletion").fill(PHRASE);
  await page.getByRole("button", { name: "Delete my account" }).click();
  await expect(page.getByRole("status")).toContainText("is being deleted");

  // Blocked first: the right password no longer signs in.
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Password").fill(PHRASE);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toHaveText("The email address or the password is wrong.");

  // Completed by the worker: the confirmation reaches the address the account had.
  await expect
    .poll(
      async () => {
        const answer = await request.get(`${MAIL_URL}/api/v1/search`, {
          params: { query: `to:${address} subject:"was deleted"` },
        });
        return ((await answer.json()) as { messages?: unknown[] }).messages?.length ?? 0;
      },
      { message: `no confirmation for ${address} in Mailpit`, timeout: 60_000 },
    )
    .toBe(1);
});
