import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { client, REQUEST_ID_HEADER } from "@/lib/api";
import { overwriteGetLocale } from "@/lib/paraglide/runtime";
import { server } from "../../../tests/server";
import { HealthPage } from "./health-page";

// A browser resolves the client's relative addresses against the page; the test environment's
// `Request` needs an absolute one.
beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
});

// The page sits in a small router of its own, since it links to the home page.
function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const rootRoute = createRootRoute();
  const routeTree = rootRoute.addChildren([
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: () => null }),
    createRoute({ getParentRoute: () => rootRoute, path: "/health", component: HealthPage }),
  ]);
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: ["/health"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

describe("the health page", () => {
  it("shows the status the API answers, through the generated client", async () => {
    server.use(
      http.get("*/healthz", () => HttpResponse.json({ status: "ok" })),
      http.get("*/readyz", () => HttpResponse.json({ status: "ready" })),
    );

    renderPage();

    expect(await screen.findByText("Process: ok")).toBeInTheDocument();
    expect(await screen.findByText("Ready to serve: ready")).toBeInTheDocument();
  });

  it("shows that the API is up but not ready", async () => {
    server.use(
      http.get("*/healthz", () => HttpResponse.json({ status: "ok" })),
      http.get("*/readyz", () => HttpResponse.json({ status: "not_ready" }, { status: 503 })),
    );

    renderPage();

    expect(await screen.findByText("Ready to serve: not_ready")).toBeInTheDocument();
    expect(await screen.findByText("Process: ok")).toBeInTheDocument();
  });

  it("says the API is not answering when the request fails", async () => {
    server.use(
      http.get("*/healthz", () => HttpResponse.error()),
      http.get("*/readyz", () => HttpResponse.json({ status: "ready" })),
    );

    renderPage();

    expect(await screen.findByText("Process: not answering")).toBeInTheDocument();
  });

  it("refuses an answer that does not match the API's schema", async () => {
    server.use(
      http.get("*/healthz", () => HttpResponse.json({ status: "surprising" })),
      http.get("*/readyz", () => HttpResponse.json({ status: "ready" })),
    );

    renderPage();

    expect(await screen.findByText("Process: not answering")).toBeInTheDocument();
  });

  it("sends a request identifier the API accepts with every request", async () => {
    const identifiers: (string | null)[] = [];
    server.use(
      http.get("*/healthz", ({ request }) => {
        identifiers.push(request.headers.get(REQUEST_ID_HEADER));
        return HttpResponse.json({ status: "ok" });
      }),
      http.get("*/readyz", ({ request }) => {
        identifiers.push(request.headers.get(REQUEST_ID_HEADER));
        return HttpResponse.json({ status: "ready" });
      }),
    );

    renderPage();
    await screen.findByText("Process: ok");
    await screen.findByText("Ready to serve: ready");

    expect(identifiers).toHaveLength(2);
    for (const identifier of identifiers) {
      expect(identifier).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    }
    expect(new Set(identifiers).size).toBe(2);
  });
});

describe("the health page in another language", () => {
  afterEach(() => {
    overwriteGetLocale(() => "en");
  });

  it("shows the French draft, disabled in production but complete", async () => {
    overwriteGetLocale(() => "fr");
    server.use(
      http.get("*/healthz", () => HttpResponse.json({ status: "ok" })),
      http.get("*/readyz", () => HttpResponse.json({ status: "not_ready" }, { status: 503 })),
    );

    renderPage();

    expect(await screen.findByText("Processus : ok")).toBeInTheDocument();
    expect(await screen.findByText("Prêt à servir : not_ready")).toBeInTheDocument();
    expect(await screen.findByText("1 vérification échoue.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "page d’accueil" })).toBeInTheDocument();
  });

  it("shows no plain English in the pseudo-locale: every text of the page is bracketed", async () => {
    overwriteGetLocale(() => "en-XA");
    server.use(
      http.get("*/healthz", () => HttpResponse.json({ status: "ok" })),
      http.get("*/readyz", () => HttpResponse.json({ status: "not_ready" }, { status: 503 })),
    );

    renderPage();

    const texts = [
      await screen.findByRole("heading"),
      ...(await screen.findAllByRole("listitem")),
      // The brackets surround the whole sentence, the link inside it included.
      (await screen.findByRole("link")).parentElement as HTMLElement,
    ];
    for (const element of texts) {
      expect(element.textContent).toMatch(/^\[.*·\]$/);
    }
  });
});
