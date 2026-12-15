import { defineConfig } from "vitest/config";

// The suite runs against a real stack, so its tests share one application and its cases may be
// slow: a longer timeout than the default, and no retry that would hide a flaky case.
export default defineConfig({
  test: {
    include: ["**/*.test.ts"],
    exclude: ["**/node_modules/**"],
    setupFiles: ["src/setup.ts"],
    testTimeout: 20_000,
    retry: 0,
  },
});
