import { expect, test } from "@playwright/test";
import { linkInMail, newAddress, PHRASE, signIn, signUp } from "./support/account";

const NEW_PHRASE = "another-correct-horse-battery-staple-9";

// The reference journey of ADR-0034: sign up, reset the password from the email read in Mailpit,
// sign in with the new one. It runs on the production image behind the HTTPS proxy, with the
// worker sending to Mailpit.
test("sign up, reset the password from the email, sign in with the new one", async ({
  page,
  request,
}) => {
  const problems: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));
  const address = newAddress();
  await signUp(page, request, address);

  await page.goto("/forgot-password");
  await page.getByLabel("Email address").fill(address);
  await page.getByRole("button", { name: "Send me the link" }).click();
  await expect(page.getByRole("status")).toContainText("If an account uses this address");

  const link = await linkInMail(request, address, "reset");
  await page.goto(link);
  await page.getByLabel("New password").fill(NEW_PHRASE);
  await page.getByRole("button", { name: "Change my password" }).click();
  await expect(page.getByRole("status")).toContainText("Your password is changed");
  // The link is out of the address bar once read (ADR-0050).
  expect(page.url()).toBe("https://localhost/reset-password");

  // The session of the sign-up ended with the reset: the old password no longer signs in.
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Password").fill(PHRASE);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toHaveText("The email address or the password is wrong.");

  await signIn(page, address, NEW_PHRASE);
  expect(problems.filter((problem) => !problem.includes("401"))).toEqual([]);
});

test("a reset for an unknown address tells the caller nothing", async ({ page, request }) => {
  const address = newAddress();

  await page.goto("/forgot-password");
  await page.getByLabel("Email address").fill(address);
  await page.getByRole("button", { name: "Send me the link" }).click();

  await expect(page.getByRole("status")).toContainText("If an account uses this address");
  // No email is sent: the sign-up email of another address is not this one's, and Mailpit holds
  // none for this address.
  await page.waitForTimeout(3000);
  const found = await request.get(
    `${process.env.MAILPIT_URL ?? "http://mailpit:8025"}/api/v1/search`,
    { params: { query: `to:${address}` } },
  );
  expect(((await found.json()) as { messages?: unknown[] }).messages ?? []).toEqual([]);
});

test("a reset link is used once", async ({ page, request }) => {
  const address = newAddress();
  await signUp(page, request, address);
  await page.goto("/forgot-password");
  await page.getByLabel("Email address").fill(address);
  await page.getByRole("button", { name: "Send me the link" }).click();
  const link = await linkInMail(request, address, "reset");
  await page.goto(link);
  await page.getByLabel("New password").fill(NEW_PHRASE);
  await page.getByRole("button", { name: "Change my password" }).click();
  await expect(page.getByRole("status")).toContainText("Your password is changed");

  // Leave the page first: the same path with a new fragment would not load it again.
  await page.goto("/sign-in");
  await page.goto(link);
  await page.getByLabel("New password").fill(`${NEW_PHRASE}-again`);
  await page.getByRole("button", { name: "Change my password" }).click();

  await expect(page.getByRole("alert")).toContainText("not valid any more");
});
