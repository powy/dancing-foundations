import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { REQUEST_ID_HEADER } from "@/lib/api";
import { client } from "@/lib/api/generated/client.gen";
import { HealthPage } from "./health-page";

// A browser resolves the client's relative addresses against the page; the test environment's
// `Request` needs an absolute one.
beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
});

function answer(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// The generated client calls the global `fetch` when a request is made, so a test replaces it.
function stubApi(answers: Record<string, Response>) {
  const calls: Request[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    calls.push(request);
    const response = answers[new URL(request.url).pathname];
    return response ?? answer({}, 404);
  });
  return calls;
}

function renderPage() {
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <HealthPage />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the health page", () => {
  it("shows the status the API answers, through the generated client", async () => {
    stubApi({ "/healthz": answer({ status: "ok" }), "/readyz": answer({ status: "ready" }) });

    renderPage();

    expect(await screen.findByText("Process: ok")).toBeInTheDocument();
    expect(await screen.findByText("Ready to serve: ready")).toBeInTheDocument();
  });

  it("says so when the API is not ready", async () => {
    stubApi({
      "/healthz": answer({ status: "ok" }),
      "/readyz": answer({ status: "not_ready" }, 503),
    });

    renderPage();

    expect(await screen.findByText("Ready to serve: not answering")).toBeInTheDocument();
    expect(await screen.findByText("Process: ok")).toBeInTheDocument();
  });

  it("refuses an answer that does not match the API's schema", async () => {
    stubApi({
      "/healthz": answer({ status: "surprising" }),
      "/readyz": answer({ status: "ready" }),
    });

    renderPage();

    expect(await screen.findByText("Process: not answering")).toBeInTheDocument();
  });

  it("sends a request identifier the API accepts with every request", async () => {
    const calls = stubApi({
      "/healthz": answer({ status: "ok" }),
      "/readyz": answer({ status: "ready" }),
    });

    renderPage();
    await screen.findByText("Process: ok");
    await screen.findByText("Ready to serve: ready");

    const identifiers = calls.map((call) => call.headers.get(REQUEST_ID_HEADER));
    expect(identifiers).toHaveLength(2);
    for (const identifier of identifiers) {
      expect(identifier).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    }
    expect(new Set(identifiers).size).toBe(2);
  });
});
