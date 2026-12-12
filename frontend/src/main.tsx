import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { config } from "zod";
import { startLanguage } from "./lib/i18n";
import { createQueryClient } from "./query-client";
import { createAppRouter } from "./router";
import "./index.css";

// zod compiles a faster parser with `new Function`, after probing whether it may: under a policy
// without `unsafe-eval` the probe fails and the browser reports a violation (ADR-0099). The
// plain parser is used, so the page runs under the policy with no report.
config({ jitless: true });

startLanguage();
const queryClient = createQueryClient();
const router = createAppRouter(queryClient);

const rootElement = document.getElementById("root");
if (rootElement === null) {
  throw new Error("The page has no element with the identifier root.");
}

createRoot(rootElement).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
