import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { client } from "@/lib/api";
import { server } from "../../../tests/server";
import { ActivityPage } from "./activity-page";

const PERSONAL = "0190d3a0-0000-7000-8000-0000000000cc";
const ORGANIZATION = "0190d3a0-0000-7000-8000-0000000000aa";
const ME = "0190d3a0-0000-7000-8000-000000000001";
const OTHER = "0190d3a0-0000-7000-8000-000000000002";

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
});

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const rootRoute = createRootRoute();
  const routeTree = rootRoute.addChildren([
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: () => null }),
    createRoute({ getParentRoute: () => rootRoute, path: "/sign-in", component: () => null }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/o/$organizationId/settings",
      component: () => null,
    }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/o/$organizationId/settings/activity",
      component: ActivityPage,
    }),
  ]);
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [`/o/${ORGANIZATION}/settings/activity`] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

const ACCOUNT = {
  id: ME,
  email: "ada@example.com",
  email_verified: true,
  display_name: null,
  default_organization_id: PERSONAL,
};
const signedIn = () => http.get("*/api/account", () => HttpResponse.json(ACCOUNT));

const event = (id: string, action: string, actor: string, details: object = {}) => ({
  id: `0190d3a0-0000-7000-8000-00000000010${id}`,
  occurred_at: "2026-12-01T10:02:00.000000Z",
  actor_type: "account",
  actor_id: actor,
  action,
  target_type: null,
  target_id: null,
  details,
});

const problem = (status: number) =>
  HttpResponse.json(
    { status, code: "forbidden", errors: [], params: {}, request_id: null },
    { status },
  );

describe("the activity page of an organization", () => {
  it("lists the events with their actor and loads the next page on request", async () => {
    const cursors: (string | null)[] = [];
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/activity`, ({ request }) => {
        const cursor = new URL(request.url).searchParams.get("cursor");
        cursors.push(cursor);
        return cursor === null
          ? HttpResponse.json({
              items: [event("1", "membership.invited", ME, { role: "admin" })],
              next_cursor: "next",
            })
          : HttpResponse.json({
              items: [event("2", "organization.renamed", OTHER)],
              next_cursor: null,
            });
      }),
    );
    renderPage();
    const user = userEvent.setup();

    expect(await screen.findByText("You invited someone as administrator.")).toBeInTheDocument();
    expect(screen.queryByText("A member renamed the organization.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show older activity" }));

    expect(await screen.findByText("A member renamed the organization.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show older activity" })).not.toBeInTheDocument();
    expect(cursors).toEqual([null, "next"]);
    expect(within(screen.getByRole("list")).getAllByRole("listitem")).toHaveLength(2);
  });

  it("CASE-ORG-042: describes an invitation sent again and one revoked", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/activity`, () =>
        HttpResponse.json({
          items: [
            event("1", "membership.invitation_revoked", OTHER, { role: "member" }),
            event("2", "membership.invitation_resent", ME, { role: "admin" }),
          ],
          next_cursor: null,
        }),
      ),
    );
    renderPage();

    expect(
      await screen.findByText("A member revoked an invitation as member."),
    ).toBeInTheDocument();
    expect(screen.getByText("You sent an invitation as administrator again.")).toBeInTheDocument();
  });

  it("words the three events of a data export", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/activity`, () =>
        HttpResponse.json({
          items: [
            event("1", "export.requested", ME),
            event("2", "export.completed", ME),
            event("3", "export.failed", ME, { reason: "too_large" }),
          ],
          next_cursor: null,
        }),
      ),
    );
    renderPage();

    expect(await screen.findByText("You asked for an export of your data.")).toBeInTheDocument();
    expect(screen.getByText("Your data export is ready.")).toBeInTheDocument();
    expect(screen.getByText("Your data export could not be made.")).toBeInTheDocument();
  });

  it("shows a code it does not know instead of failing", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/activity`, () =>
        HttpResponse.json({ items: [event("1", "future.thing", OTHER)], next_cursor: null }),
      ),
    );
    renderPage();

    expect(await screen.findByText("A member did something (future.thing).")).toBeInTheDocument();
  });

  it("says so when there is nothing yet", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/activity`, () =>
        HttpResponse.json({ items: [], next_cursor: null }),
      ),
    );
    renderPage();

    expect(await screen.findByText(/Nothing has happened/)).toBeInTheDocument();
  });

  it("tells a caller who is not an owner that the page is not theirs", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/activity`, () => problem(403)),
    );
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("Only the owners");
  });
});
