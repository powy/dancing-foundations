import { defineConfig } from "vitest/config";

// The suite runs against a real stack, so its tests share one application and its cases may be
// slow: a longer timeout than the default, and no retry that would hide a flaky case. The cases
// of `process/` stop and start processes of the stack (CTR-R30): their files run one after the
// other, as ADR-0124 rule 9 asks of what touches a stopped container.
const shared = {
  setupFiles: ["src/setup.ts"],
  testTimeout: 20_000,
  retry: 0,
};

export default defineConfig({
  test: {
    projects: [
      {
        test: {
          ...shared,
          name: "api",
          include: ["**/*.test.ts"],
          exclude: ["**/node_modules/**", "process/**"],
        },
      },
      {
        test: {
          ...shared,
          name: "process",
          include: ["process/**/*.test.ts"],
          exclude: ["**/node_modules/**"],
          fileParallelism: false,
        },
      },
    ],
  },
});
