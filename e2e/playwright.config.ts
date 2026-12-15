import { defineConfig, devices } from "@playwright/test";

// The suite runs inside Playwright's official container, in the network namespace of the HTTPS
// proxy, so the address is the one ADR-0082 names: `https://localhost` (ADR-0034, ADR-0101).
// The proxy's certificate comes from its own private authority, which no machine trusts:
// the test accepts it instead of installing it anywhere.
//
// The smoke test runs in Chromium only (ADR-0101). The session cookie test runs in the three
// browsers (ADR-0082): they treat a `Secure` cookie and the `__Host-` prefix differently.
const SESSION_COOKIE_TEST = /session-cookie\.spec\.ts/;

export default defineConfig({
  testDir: "./tests",
  outputDir: "./test-results",
  fullyParallel: true,
  forbidOnly: true,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "https://localhost",
    ignoreHTTPSErrors: true,
    trace: "retain-on-failure",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "firefox", use: { ...devices["Desktop Firefox"] }, testMatch: SESSION_COOKIE_TEST },
    { name: "webkit", use: { ...devices["Desktop Safari"] }, testMatch: SESSION_COOKIE_TEST },
  ],
});
