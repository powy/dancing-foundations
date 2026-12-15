import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { client, REQUEST_ID_HEADER } from "@/lib/api";
import { server } from "../../../tests/server";
import { HealthPage } from "./health-page";

// A browser resolves the client's relative addresses against the page; the test environment's
// `Request` needs an absolute one.
beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
});

function renderPage() {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <HealthPage />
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
