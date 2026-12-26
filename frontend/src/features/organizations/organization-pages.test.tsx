import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { client } from "@/lib/api";
import { server } from "../../../tests/server";
import { CreateOrganizationPage } from "./create-organization-page";
import { OrganizationSettingsPage } from "./organization-settings-page";

const PERSONAL = "0190d3a0-0000-7000-8000-0000000000cc";
const ORGANIZATION = "0190d3a0-0000-7000-8000-0000000000aa";

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  // An owner's page ends with a form that reads the sign-in methods.
  server.use(
    http.get("*/api/account/sign-in-methods", () =>
      HttpResponse.json({
        methods: [{ id: "0190d3a0-0000-7000-8000-000000000012", kind: "password", issuer: null }],
      }),
    ),
  );
});

function renderPage(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const rootRoute = createRootRoute();
  const routeTree = rootRoute.addChildren([
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: () => null }),
    createRoute({ getParentRoute: () => rootRoute, path: "/sign-in", component: () => null }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/o/new",
      component: CreateOrganizationPage,
    }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/o/$organizationId/settings",
      component: OrganizationSettingsPage,
    }),
  ]);
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

const ACCOUNT = {
  id: "0190d3a0-0000-7000-8000-000000000001",
  email: "ada@example.com",
  email_verified: true,
  display_name: null,
  default_organization_id: PERSONAL,
};

const TEAM = { id: ORGANIZATION, name: "Acme", is_personal: false, role: "owner", version: 1 };

const problem = (status: number, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ status, errors: [], params: {}, request_id: null, ...extra }, { status });

const signedIn = () => http.get("*/api/account", () => HttpResponse.json(ACCOUNT));
const signedOut = () => http.get("*/api/account", () => problem(401, { code: "unauthenticated" }));
const reads = (organization: object) =>
  http.get(`*/api/orgs/${ORGANIZATION}`, () => HttpResponse.json(organization));

describe("the page that creates an organization", () => {
  it("sends the name and opens the general page of the organization it made", async () => {
    let sent: unknown;
    server.use(
      signedIn(),
      http.post("*/api/orgs", async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json(TEAM, { status: 201 });
      }),
      reads(TEAM),
    );
    const router = renderPage("/o/new");
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Organization name"), "Acme");
    await user.click(screen.getByRole("button", { name: "Create the organization" }));

    expect(
      await screen.findByRole("heading", { name: "Organization settings" }),
    ).toBeInTheDocument();
    expect(sent).toEqual({ name: "Acme" });
    expect(router.state.location.pathname).toBe(`/o/${ORGANIZATION}/settings`);
  });

  it("says when the name is refused and stays on the page", async () => {
    server.use(
      signedIn(),
      http.post("*/api/orgs", () => problem(422, { code: "validation_failed" })),
    );
    renderPage("/o/new");
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Organization name"), "   ");
    await user.click(screen.getByRole("button", { name: "Create the organization" }));

    expect(await screen.findByText(/Enter a name of 1 to 100/)).toBeInTheDocument();
    expect(screen.getByLabelText("Organization name")).toBeInTheDocument();
  });

  it("says when the account belongs to as many organizations as it may", async () => {
    server.use(
      signedIn(),
      http.post("*/api/orgs", () => problem(409, { code: "organization_limit_reached" })),
    );
    renderPage("/o/new");
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Organization name"), "Acme");
    await user.click(screen.getByRole("button", { name: "Create the organization" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You already belong to as many organizations as an account may.",
    );
    expect(screen.getByLabelText("Organization name")).toHaveValue("Acme");
  });

  it("sends the same key again for the same name, and a new one once the name changed", async () => {
    const keys: Array<string | null> = [];
    server.use(
      signedIn(),
      http.post("*/api/orgs", ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key"));
        return HttpResponse.error();
      }),
    );
    renderPage("/o/new");
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Organization name"), "Acme");
    await user.click(screen.getByRole("button", { name: "Create the organization" }));
    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "Create the organization" }));
    await waitFor(() => expect(keys).toHaveLength(2));
    await user.type(screen.getByLabelText("Organization name"), "!");
    await user.click(screen.getByRole("button", { name: "Create the organization" }));
    await waitFor(() => expect(keys).toHaveLength(3));

    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("does not send an empty name", async () => {
    server.use(signedIn());
    renderPage("/o/new");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Create the organization" }));

    expect(await screen.findByText(/Enter a name of 1 to 100/)).toBeInTheDocument();
  });

  it("invites a visitor with no session to sign in", async () => {
    server.use(signedOut());
    renderPage("/o/new");

    expect(await screen.findByRole("status")).toHaveTextContent("You are not signed in.");
  });
});

describe("the general page of an organization", () => {
  it("shows the name and the role, and saves a new name with the version it displayed", async () => {
    let headers: Headers | undefined;
    server.use(
      signedIn(),
      reads(TEAM),
      http.patch(`*/api/orgs/${ORGANIZATION}`, async ({ request }) => {
        headers = request.headers;
        return HttpResponse.json({ ...TEAM, name: "Acme Corp", version: 2 });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    const field = await screen.findByLabelText("Organization name");
    expect(field).toHaveValue("Acme");
    expect(screen.getByText("Your role: owner")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Go to the main page of this organization" }),
    ).toHaveAttribute("href", `/o/${ORGANIZATION}`);
    await user.clear(field);
    await user.type(field, "Acme Corp");
    await user.click(screen.getByRole("button", { name: "Save the name" }));

    expect(await screen.findByText("The name was saved.")).toBeInTheDocument();
    expect(headers?.get("if-match")).toBe('"1"');
    expect(screen.getByLabelText("Organization name")).toHaveValue("Acme Corp");
  });

  it("offers no form for the personal organization", async () => {
    server.use(signedIn(), reads({ ...TEAM, name: null, is_personal: true }));
    renderPage(`/o/${ORGANIZATION}/settings`);

    expect(await screen.findByText(/This is your personal organization/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Organization name")).not.toBeInTheDocument();
  });

  it("says when the organization changed since it was read, and reloads it", async () => {
    let version = 1;
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}`, () =>
        HttpResponse.json({ ...TEAM, name: version === 1 ? "Acme" : "Elsewhere", version }),
      ),
      http.patch(`*/api/orgs/${ORGANIZATION}`, () => {
        version = 2;
        return problem(412, { code: "precondition_failed" });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Organization name"), "!");
    await user.click(screen.getByRole("button", { name: "Save the name" }));
    expect(await screen.findByText(/Someone else changed/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reload" }));

    expect(await screen.findByDisplayValue("Elsewhere")).toBeInTheDocument();
  });

  it("says when the caller may not rename", async () => {
    server.use(
      signedIn(),
      reads({ ...TEAM, role: "member" }),
      http.patch(`*/api/orgs/${ORGANIZATION}`, () => problem(403, { code: "forbidden" })),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Save the name" }));

    expect(await screen.findByText(/not allowed to rename/)).toBeInTheDocument();
  });

  it("says when the organization does not exist for the caller", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}`, () => problem(404, { code: "not_found" })),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);

    expect(await screen.findByText(/does not exist/)).toBeInTheDocument();
  });
});
