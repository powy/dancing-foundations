import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { Button } from "@/components/ui/button";
import type { AccountRead } from "@/components/use-account";
import { client } from "@/lib/api";
import { server } from "../tests/server";
import { createQueryClient } from "./query-client";
import { createAppRouter } from "./router";

const PERSONAL = "0190d3a0-0000-7000-8000-0000000000cc";
const ACCOUNT = {
  id: "0190d3a0-0000-7000-8000-000000000001",
  email: "ada@example.com",
  email_verified: true,
  display_name: null,
  default_organization_id: PERSONAL,
};

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
});

const signedIn = () => http.get("*/api/account", () => HttpResponse.json(ACCOUNT));
const signedOut = () => http.get("*/api/account", () => new HttpResponse(null, { status: 401 }));
const personalOrganization = () =>
  http.get(`*/api/orgs/${PERSONAL}`, () =>
    HttpResponse.json({ id: PERSONAL, name: null, is_personal: true, role: "owner", version: 1 }),
  );

// The application's own router and query client, so its cache lifetime is the real one. `cached`
// is what an earlier page left in the cache.
function openRootAddress(cached?: AccountRead) {
  // A client of its own for each test, so no state leaks between tests (ADR-0033).
  const queryClient = createQueryClient();
  if (cached !== undefined) {
    queryClient.setQueryData(["account"], cached);
  }
  const history = createMemoryHistory({ initialEntries: ["/sign-in", "/"] });
  const router = createAppRouter(queryClient, history);
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

describe("the root address", () => {
  it("shows a visitor with no session how to sign up and sign in", async () => {
    server.use(signedOut());
    const router = openRootAddress();

    expect(await screen.findByRole("link", { name: "Create an account" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "sign in" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  it("sends a signed-in account to the main page of its default organization", async () => {
    server.use(signedIn(), personalOrganization());
    const router = openRootAddress();

    expect(await screen.findByRole("heading", { name: "Personal" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/o/${PERSONAL}`);
    // The redirect takes the place of the root address, so going back does not come here again.
    router.history.back();
    await waitFor(() => expect(router.state.location.pathname).toBe("/sign-in"));
  });

  it("asks again who is signed in when the cache says nobody was", async () => {
    server.use(signedIn(), personalOrganization());
    const router = openRootAddress({ kind: "signed_out" });

    await waitFor(() => expect(router.state.location.pathname).toBe(`/o/${PERSONAL}`));
    expect(await screen.findByRole("heading", { name: "Personal" })).toBeInTheDocument();
  });

  it("does not send away a visitor who has just signed out", async () => {
    server.use(signedOut());
    const router = openRootAddress({ kind: "account", account: ACCOUNT });

    expect(await screen.findByRole("link", { name: "Create an account" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  it("says so when the account cannot be read", async () => {
    server.use(http.get("*/api/account", () => new HttpResponse(null, { status: 503 })));
    openRootAddress();

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create an account" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "sign in" })).toBeInTheDocument();
  });
});

describe("the application", () => {
  it("renders a shared component with the text it is given", () => {
    const label = "Save";

    render(<Button variant="outline">{label}</Button>);

    expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
  });
});
