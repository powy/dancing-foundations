import { type APIRequestContext, expect, type Page } from "@playwright/test";
import { textOfMail } from "./account";

// The process of the application that signs in through the mock identity provider, on its own
// port of the proxy (`infra/e2e/oidc.yml`).
const PROVIDER_URL = process.env.E2E_PROVIDER_URL ?? "https://localhost:8445";
// The one person the provider's issuer `new-person` announces (`infra/oidc/config.json`): one
// test of the suite signs them up.
const NEW_PERSON = "new-person@example.org";

type ProviderAccount = { baseUrl: string; address: string };

// Signs up the person the provider announces and ends signed in, with no password. No page starts
// a provider sign-in yet, so the test asks the API for the provider's address as a page would.
export async function signUpThroughProvider(
  page: Page,
  request: APIRequestContext,
): Promise<ProviderAccount> {
  const started = await page.request.post(`${PROVIDER_URL}/api/auth/oidc/sign-in`, {
    headers: { Origin: PROVIDER_URL, "X-CSRF-Protection": "1" },
  });
  expect(started.status()).toBe(200);
  const { authorization_url } = (await started.json()) as { authorization_url: string };
  // The provider answers without a login page and sends the browser back.
  await page.goto(authorization_url);
  await expect(page).toHaveURL(new RegExp(`^${PROVIDER_URL}/sign-in`));

  const text = await textOfMail(request, `to:${NEW_PERSON} subject:"Confirm your email address"`);
  const link = text.match(/https:\/\/\S+\/signup\/provider#token=\S+/)?.[0];
  expect(link, "the email holds the link of the page").toBeDefined();
  await page.goto(link ?? "");
  await page.getByLabel("I accept the terms of use").check();
  await page.getByRole("button", { name: "Create my account" }).click();
  await expect(page.getByRole("status")).toContainText(`signed in as ${NEW_PERSON}`);
  return { baseUrl: PROVIDER_URL, address: NEW_PERSON };
}

// The code of the email that confirms a person's identity.
export async function codeInMail(request: APIRequestContext, address: string): Promise<string> {
  const text = await textOfMail(request, `to:${address} subject:"Your confirmation code"`);
  const code = text.match(/\b[0-9]{8}\b/)?.[0];
  expect(code, "the email holds a code of 8 digits").toBeDefined();
  return code ?? "";
}
