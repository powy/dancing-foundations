import { fileURLToPath } from "node:url";
import { paraglideVitePlugin } from "@inlang/paraglide-js";
import tailwindcss from "@tailwindcss/vite";
import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";
import { prepareProject } from "./tools/messages-project.ts";

function port(name: string, value: string | undefined, fallback: number): number {
  if (value === undefined || value === "") {
    return fallback;
  }
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 1 || parsed > 65535) {
    throw new Error(`${name} must be a port number between 1 and 65535.`);
  }
  return parsed;
}

// The development server forwards the API's addresses to `dev:api`, so the page calls them with
// relative addresses, as it does in production (ADR-0018, ADR-0082).
function apiTarget(value: string | undefined): string {
  return `http://127.0.0.1:${port("API_PORT", value, 8000)}`;
}

// The router plugin comes before the React one, as its documentation asks: it writes
// `src/routeTree.gen.ts` from the files of `src/routes/`.
//
// Paraglide compiles the messages when Vite starts (a change to a catalog needs a restart). Development
// and tests also compile the French draft and the pseudo-locale; a build compiles the enabled
// languages only (`tools/messages-project.ts`, ADR-0076).
export default defineConfig(({ command, mode }) => ({
  plugins: [
    tanstackRouter({ target: "react", autoCodeSplitting: true }),
    paraglideVitePlugin(
      prepareProject({
        pseudo: command === "serve" || mode === "test",
        enabled: process.env.ENABLED_LOCALES,
      }),
    ),
    react(),
    tailwindcss(),
  ],
  // The port comes from `WEB_PORT` (`.env.example`); a busy port is an error, not another port.
  // The address is IPv4's loopback, as for the API: `localhost` may resolve to `::1` alone, where
  // the clean-start check, which probes 127.0.0.1, would not find the server.
  server: {
    host: "127.0.0.1",
    port: port("WEB_PORT", process.env.WEB_PORT, 5173),
    strictPort: true,
    proxy: Object.fromEntries(
      ["/api/", "/healthz", "/readyz"].map((path) => [
        path,
        { target: apiTarget(process.env.API_PORT) },
      ]),
    ),
  },
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}", "tests/**/*.test.{ts,tsx}"],
  },
}));
