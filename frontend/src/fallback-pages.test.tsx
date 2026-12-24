import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { client } from "@/lib/api";
import { overwriteGetLocale } from "@/lib/paraglide/runtime";
import { server } from "../tests/server";
import { createQueryClient } from "./query-client";
import { createAppRouter } from "./router";

const FAILURE = "a detail nobody should read";

// One real page of the application that fails while it renders.
vi.mock("@/features/legal/notice-page", () => ({
  NoticePage: () => {
    throw new Error(FAILURE);
  },
}));

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  overwriteGetLocale(() => "en");
  server.use(http.get("*/api/account", () => new HttpResponse(null, { status: 401 })));
});

afterEach(() => {
  vi.restoreAllMocks();
});

function openAddress(address: string) {
  const queryClient = createQueryClient();
  const router = createAppRouter(queryClient, createMemoryHistory({ initialEntries: [address] }));
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

// React and the router report a caught failure on the console: expected here, so kept quiet.
function silenceConsole() {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
}

describe("the not-found page", () => {
  it.each(["/nowhere", "/account/nowhere", "/o/some-organization/nowhere"])(
    "is shown at the unknown address %s, above the footer",
    async (address) => {
      openAddress(address);

      expect(
        await screen.findByRole("heading", { level: 1, name: "Page not found" }),
      ).toBeInTheDocument();
      expect(screen.getByRole("navigation", { name: "Legal information" })).toBeInTheDocument();
    },
  );

  it("leads back to the home page", async () => {
    const router = openAddress("/nowhere");

    await userEvent.click(await screen.findByRole("link", { name: "home page" }));

    expect(await screen.findByRole("link", { name: "Create an account" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
    expect(screen.queryByRole("heading", { name: "Page not found" })).not.toBeInTheDocument();
  });

  it("is translated", async () => {
    overwriteGetLocale(() => "fr");
    openAddress("/nowhere");

    expect(await screen.findByRole("heading", { name: "Page introuvable" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "page d’accueil" })).toBeInTheDocument();
  });
});

describe("the error page", () => {
  it("takes the place of a page that fails, above the footer, without the failure's detail", async () => {
    silenceConsole();
    openAddress("/legal/notice");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Something went wrong" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Legal information" })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(FAILURE);
  });

  it("leads back to the home page", async () => {
    silenceConsole();
    const router = openAddress("/legal/notice");

    await userEvent.click(await screen.findByRole("link", { name: "home page" }));

    expect(await screen.findByRole("link", { name: "Create an account" })).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(screen.queryByRole("heading", { name: "Something went wrong" })).not.toBeInTheDocument();
  });

  it("is translated", async () => {
    silenceConsole();
    overwriteGetLocale(() => "fr");
    openAddress("/legal/notice");

    expect(
      await screen.findByRole("heading", { name: "Une erreur s’est produite" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "page d’accueil" })).toBeInTheDocument();
  });
});
