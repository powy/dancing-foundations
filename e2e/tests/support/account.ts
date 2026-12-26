import { type APIRequestContext, expect, type Page } from "@playwright/test";

// What a test types in the field of the secret: long enough for the default rule (ADR-0072) and
// not in the list of common ones.
export const PHRASE = "correct-horse-battery-staple-7";

const MAIL_URL = process.env.MAILPIT_URL ?? "http://mailpit:8025";

type Found = { messages?: { ID: string }[] };
type Message = { Text: string };

// An address no other test uses, so the one email a test waits for is its own.
export function newAddress(): string {
  return `ada-${crypto.randomUUID()}@example.com`;
}

// The text of the email Mailpit finds for `query`: the worker sends it after the request commits,
// so the test waits for it.
export async function textOfMail(request: APIRequestContext, query: string): Promise<string> {
  let identifier = "";
  await expect
    .poll(
      async () => {
        const answer = await request.get(`${MAIL_URL}/api/v1/search`, { params: { query } });
        const found = (await answer.json()) as Found;
        identifier = found.messages?.[0]?.ID ?? "";
        return identifier;
      },
      { message: `no email for ${query} in Mailpit`, timeout: 30_000 },
    )
    .not.toBe("");
  const message = (await (
    await request.get(`${MAIL_URL}/api/v1/message/${identifier}`)
  ).json()) as Message;
  return message.Text;
}

// The link of the email sent to `address`.
export async function linkInMail(
  request: APIRequestContext,
  address: string,
  kind: "signup" | "reset" | "invite" = "signup",
): Promise<string> {
  // An address gets several emails over a journey: the others are found by their subject.
  const subject =
    kind === "reset"
      ? ' subject:"Reset your password"'
      : kind === "invite"
        ? ' subject:"invited to join"'
        : "";
  const text = await textOfMail(request, `to:${address}${subject}`);
  const link = text.match(
    kind === "reset"
      ? /https:\/\/\S+\/reset-password#token=\S+/
      : kind === "invite"
        ? /https:\/\/\S+\/invite#token=\S+/
        : /https:\/\/\S+\/signup\/complete#token=\S+/,
  );
  expect(link, "the email holds the link of the page").not.toBeNull();
  return link?.[0] ?? "";
}

// Signs up through the pages, reading the email in Mailpit, and ends signed in. Returns the link.
export async function signUp(
  page: Page,
  request: APIRequestContext,
  address: string,
): Promise<string> {
  await page.goto("/signup");
  await page.getByLabel("Email address").fill(address);
  await page.getByRole("button", { name: "Send me the link" }).click();
  await expect(page.getByRole("status")).toContainText("is on its way");

  const link = await linkInMail(request, address);
  await page.goto(link);
  await page.getByLabel("Password").fill(PHRASE);
  await page.getByLabel("I accept the terms of use").check();
  await page.getByRole("button", { name: "Create my account" }).click();
  await expect(page.getByRole("status")).toContainText(`signed in as ${address}`);
  return link;
}

export async function signOut(page: Page): Promise<void> {
  await page.goto("/sign-out");
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("status")).toContainText("You are signed out.");
}

export async function signIn(page: Page, address: string, phrase = PHRASE): Promise<void> {
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Password").fill(phrase);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("status")).toContainText(`signed in as ${address}`);
}
