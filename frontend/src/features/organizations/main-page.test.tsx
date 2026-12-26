import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { client } from "@/lib/api";
import { overwriteGetLocale } from "@/lib/paraglide/runtime";
import { server } from "../../../tests/server";
import { OrganizationMainPage } from "./main-page";

const TEAM = "0190d3a0-0000-7000-8000-0000000000aa";
const PERSONAL = "0190d3a0-0000-7000-8000-0000000000cc";

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  overwriteGetLocale(() => "en");
});

function renderMainPage(organizationId: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const rootRoute = createRootRoute();
  const router = createRouter({
    routeTree: rootRoute.addChildren([
      createRoute({
        getParentRoute: () => rootRoute,
        path: "/o/$organizationId",
        component: OrganizationMainPage,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: [`/o/${organizationId}`] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

const signedIn = () =>
  http.get("*/api/account", () =>
    HttpResponse.json({
      id: "0190d3a0-0000-7000-8000-000000000001",
      email: "ada@example.com",
      email_verified: true,
      display_name: null,
      default_organization_id: PERSONAL,
    }),
  );
const reads = (organization: { id: string; name: string | null; is_personal: boolean }) =>
  http.get(`*/api/orgs/${organization.id}`, () =>
    HttpResponse.json({ role: "member", version: 1, ...organization }),
  );
const readsTeam = () => reads({ id: TEAM, name: "Acme", is_personal: false });
const readsPersonal = () => reads({ id: PERSONAL, name: null, is_personal: true });

describe("the main page of an organization", () => {
  it("names a team organization and links to its items, its settings and the home page", async () => {
    server.use(signedIn(), readsTeam());
    renderMainPage(TEAM);

    expect(await screen.findByRole("heading", { name: "Acme" })).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "See the items of this organization" }),
    ).toHaveAttribute("href", `/o/${TEAM}/items`);
    expect(screen.getByRole("link", { name: "Organization settings" })).toHaveAttribute(
      "href",
      `/o/${TEAM}/settings`,
    );
    expect(screen.getByRole("link", { name: "home page" })).toHaveAttribute("href", "/");
  });

  it("names the personal organization in the interface's language, without its settings", async () => {
    server.use(signedIn(), readsPersonal());
    renderMainPage(PERSONAL);

    expect(await screen.findByRole("heading", { name: "Personal" })).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "See the items of this organization" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Organization settings" })).toBeNull();
    // The home page is this one.
    expect(screen.queryByRole("link", { name: "home page" })).toBeNull();
  });

  it("is translated", async () => {
    overwriteGetLocale(() => "fr");
    server.use(signedIn(), readsPersonal());
    renderMainPage(PERSONAL);

    expect(await screen.findByRole("heading", { name: "Personnel" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Page principale" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Votre compte" })).toBeInTheDocument();
  });

  it("says so when the organization cannot be read", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${TEAM}`, () => new HttpResponse(null, { status: 503 })),
    );
    renderMainPage(TEAM);

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong");
  });

  it("opens and closes the account menu, with the profile, the settings and the sign-out", async () => {
    server.use(signedIn(), readsPersonal());
    renderMainPage(PERSONAL);

    const icon = await screen.findByRole("button", { name: "Your account" });
    expect(icon).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("link", { name: "Your profile" })).toBeNull();

    await userEvent.click(icon);
    expect(icon).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: "Your profile" })).toHaveAttribute(
      "href",
      "/account/profile",
    );
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute(
      "href",
      "/account/settings",
    );
    expect(screen.getByRole("link", { name: "Sign out" })).toHaveAttribute("href", "/sign-out");

    await userEvent.click(icon);
    expect(screen.queryByRole("link", { name: "Your profile" })).toBeNull();
  });

  it("tells an account that is no member that there is nothing to see, with a way home", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${TEAM}`, () => new HttpResponse(null, { status: 404 })),
    );
    renderMainPage(TEAM);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This organization does not exist, or you are not a member of it.",
    );
    expect(screen.getByRole("link", { name: "home page" })).toBeInTheDocument();
  });

  it("invites a visitor with no session to sign in", async () => {
    server.use(http.get("*/api/account", () => new HttpResponse(null, { status: 401 })));
    renderMainPage(TEAM);

    expect(await screen.findByRole("status")).toHaveTextContent("You are not signed in.");
    expect(screen.queryByRole("button", { name: "Your account" })).toBeNull();
  });
});
