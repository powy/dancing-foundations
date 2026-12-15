import { expect, test } from "@playwright/test";
import { newAddress, PHRASE, signIn, signOut, signUp } from "./support/account";

// The reference journey of ADR-0034, up to the reset: sign up through the pages with the link of
// the email read in Mailpit, sign out, sign in. It runs on the production image behind the HTTPS
// proxy, with the worker sending to Mailpit.
test("sign up with the link read in Mailpit, sign out, sign in", async ({ page, request }) => {
  const problems: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));
  const address = newAddress();

  await signUp(page, request, address);
  // The link is out of the address bar once read (ADR-0050).
  expect(page.url()).toBe("https://localhost/signup/complete");

  await signOut(page);
  await signIn(page, address);
  expect(problems).toEqual([]);
});

test("a link is used once", async ({ page, request }) => {
  const link = await signUp(page, request, newAddress());

  // Leave the page first: the same path with a new fragment would not load it again.
  await page.goto("/sign-in");
  await page.goto(link);
  await page.getByLabel("Password").fill(PHRASE);
  await page.getByLabel("I accept the terms of use").check();
  await page.getByRole("button", { name: "Create my account" }).click();

  await expect(page.getByRole("alert")).toContainText("not valid any more");
});

test("a wrong password is refused with one message", async ({ page, request }) => {
  const address = newAddress();
  await signUp(page, request, address);
  await signOut(page);

  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Password").fill(`${PHRASE}-not`);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByRole("alert")).toHaveText("The email address or the password is wrong.");
});
