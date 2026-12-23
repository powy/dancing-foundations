import { expect, test } from "@playwright/test";
import { linkInMail, newAddress, signIn, signOut, signUp } from "./support/account";

// The members page and the invitation page (C11): an owner invites an address, the person signs
// up and accepts the link, then the owner changes their role and removes them, all through the
// pages, with the email read in Mailpit.
test("invite, accept, change the role and remove a member through the pages", async ({
  page,
  request,
}) => {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(error.message));
  const owner = newAddress();
  const guest = newAddress();

  // The guest's account exists first: its sign-up email is the first one the address gets.
  await signUp(page, request, guest);
  await signOut(page);
  await signUp(page, request, owner);
  await page.goto("/o/new");
  await page.getByLabel("Organization name").fill("Acme");
  await page.getByRole("button", { name: "Create the organization" }).click();
  await expect(page.getByText("Your role: owner")).toBeVisible();
  const membersUrl = `${page.url()}/members`;

  await page
    .getByRole("link", { name: "See the members and invitations of this organization" })
    .click();
  await expect(page.getByRole("heading", { name: "Members", level: 1 })).toBeVisible();
  await page.getByLabel("Email address").fill(guest);
  await page.getByLabel("Role", { exact: true }).selectOption("member");
  await page.getByRole("button", { name: "Send the invitation" }).click();
  await expect(page.getByRole("status")).toContainText("The invitation was sent.");
  await expect(page.getByText(guest, { exact: true })).toBeVisible();
  await signOut(page);

  // The invited person signs in with the address and follows the link of the email.
  await signIn(page, guest);
  const link = await linkInMail(request, guest, "invite");
  await page.goto(link);
  await expect(page.getByText(/You are invited to join Acme as member/)).toBeVisible();
  await page.getByRole("button", { name: "Accept the invitation" }).click();
  await expect(page.getByText("Your role: member")).toBeVisible();
  await expect(page).toHaveURL(/\/o\/[0-9a-f-]{36}\/settings$/);

  // A member sees the list and no action on it.
  await page
    .getByRole("link", { name: "See the members and invitations of this organization" })
    .click();
  // A member sees no address but their own role, and no action.
  await expect(page.getByText(/Role: owner/)).toBeVisible();
  await expect(page.getByText(/Role: member/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Remove/ })).toHaveCount(0);
  await expect(page.getByLabel("Email address")).toHaveCount(0);
  await signOut(page);

  await signIn(page, owner);
  await page.goto(membersUrl);
  await expect(page.getByText(guest, { exact: true })).toBeVisible();
  await page.getByLabel(`Role of ${guest}`).selectOption("admin");
  await expect(page.getByText(/Role: administrator/)).toBeVisible();
  await page.reload();
  await expect(page.getByLabel(`Role of ${guest}`)).toHaveValue("admin");

  await page.getByRole("button", { name: `Remove ${guest}` }).click();
  await expect(page.getByText(guest, { exact: true })).toHaveCount(0);
  await page.reload();
  await expect(page.getByText(owner, { exact: true })).toBeVisible();
  await expect(page.getByText(guest, { exact: true })).toHaveCount(0);
  expect(problems).toEqual([]);
});
