import { expect, test } from "@playwright/test";

test("the health page loads over HTTPS under the security headers and shows the API's health", async ({
  page,
}) => {
  // A page that breaks its own policy is reported by the browser, not by the page.
  const problems: string[] = [];
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      console.error(`CSP violation: ${event.violatedDirective} ${event.blockedURI}`);
    });
  });
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(message.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));

  const response = await page.goto("/health");

  expect(response).not.toBeNull();
  expect(page.url()).toBe("https://localhost/health");
  expect(await response?.securityDetails()).not.toBeNull();
  const headers = response?.headers() ?? {};
  expect(headers["strict-transport-security"]).toContain("max-age=");
  expect(headers["content-security-policy"]).toContain("default-src 'self'");

  await expect(page.getByText("Process: ok")).toBeVisible();
  await expect(page.getByText("Ready to serve: ready")).toBeVisible();
  expect(problems).toEqual([]);
});

test("the four legal pages open without a session and the footer links to them", async ({
  page,
}) => {
  // From a page that is not a legal one: the footer is on every page.
  await page.goto("/sign-in");
  await page
    .getByRole("navigation", { name: "Legal information" })
    .getByRole("link", { name: "Legal notice" })
    .click();
  await expect(page.getByRole("heading", { level: 1, name: "Legal notice" })).toBeVisible();

  const footer = page.getByRole("navigation", { name: "Legal information" });
  for (const title of ["Privacy policy", "Cookie policy", "Terms of use"]) {
    await footer.getByRole("link", { name: title }).click();
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
  }
  await expect(page.getByRole("button", { name: "Accept" })).toHaveCount(0);
  // No optional cookie: the browser holds at most the language cookie, and no stored choice.
  const names = (await page.context().cookies()).map((cookie) => cookie.name);
  expect(names.filter((name) => name !== "PARAGLIDE_LOCALE")).toEqual([]);
  expect(await page.evaluate(() => window.localStorage.getItem("consent"))).toBeNull();
});
