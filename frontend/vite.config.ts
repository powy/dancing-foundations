import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import { tanstackRouter } from "@tanstack/router-plugin/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

function webPort(value: string | undefined): number {
  if (value === undefined || value === "") {
    return 5173;
  }
  const port = Number(value);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error("WEB_PORT must be a port number between 1 and 65535.");
  }
  return port;
}

// The router plugin comes before the React one, as its documentation asks: it writes
// `src/routeTree.gen.ts` from the files of `src/routes/`.
export default defineConfig({
  plugins: [tanstackRouter({ target: "react", autoCodeSplitting: true }), react(), tailwindcss()],
  // The port comes from `WEB_PORT` (`.env.example`); a busy port is an error, not another port.
  server: { port: webPort(process.env.WEB_PORT), strictPort: true },
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}", "tests/**/*.test.{ts,tsx}"],
  },
});
