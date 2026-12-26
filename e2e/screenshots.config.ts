import { defineConfig, devices } from "@playwright/test";
import suite from "./playwright.config";

// The pictures of the README (`mise run screenshots`), on the stack and in the container of the
// end-to-end suite (ADR-0101). A configuration of its own, so `mise run e2e` takes no picture.
export default defineConfig({
  ...suite,
  testDir: "./screenshots",
  // Playwright empties this folder first: the traces of a failed `mise run e2e` stay beside it.
  outputDir: "./test-results/screenshots",
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // Narrow, as the pages are one column, and sharp on a dense screen.
        viewport: { width: 560, height: 400 },
        deviceScaleFactor: 2,
        locale: "en-US",
        timezoneId: "UTC",
      },
    },
  ],
});
