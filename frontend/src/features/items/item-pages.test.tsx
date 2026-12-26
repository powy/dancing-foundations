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
import { ItemDetailPage } from "./item-detail-page";
import { ItemsListPage } from "./items-list-page";
import { NewItemPage } from "./new-item-page";

const PERSONAL = "0190d3a0-0000-7000-8000-0000000000cc";
const ORGANIZATION = "0190d3a0-0000-7000-8000-0000000000aa";
const ITEM = "0190d3a0-0000-7000-8000-0000000000bb";
const ACCOUNT = {
  id: "0190d3a0-0000-7000-8000-000000000001",
  email: "ada@example.com",
  email_verified: true,
  display_name: null,
  default_organization_id: PERSONAL,
};

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  // The detail page lists the item's attachments too; these tests are about the item.
  server.use(
    http.get(`*/api/orgs/${ORGANIZATION}/items/${ITEM}/attachments`, () =>
      HttpResponse.json({ attachments: [], next_cursor: null }),
    ),
  );
});

function renderAt(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const rootRoute = createRootRoute();
  const page = (to: string, component: () => React.ReactNode) =>
    createRoute({ getParentRoute: () => rootRoute, path: to, component });
  const routeTree = rootRoute.addChildren([
    page("/", () => null),
    page("/sign-in", () => null),
    page("/o/$organizationId/items", ItemsListPage),
    page("/o/$organizationId/items/new", NewItemPage),
    page("/o/$organizationId/items/$itemId", ItemDetailPage),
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

const signedIn = () => http.get("*/api/account", () => HttpResponse.json(ACCOUNT));

const item = (version: number, title = "Chair", description: string | null = "Oak") => ({
  id: ITEM,
  title,
  description,
  created_by: ACCOUNT.id,
  created_at: "2026-12-01T10:00:00.000000Z",
  updated_at: "2026-12-01T10:00:00.000000Z",
  version,
});

const problem = (status: number, code: string) =>
  HttpResponse.json({ status, code, errors: [], params: {}, request_id: null }, { status });

describe("the list of items", () => {
  it("lists the titles, asks for the order chosen and loads the next page", async () => {
    const asked: string[] = [];
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/items`, ({ request }) => {
        const url = new URL(request.url);
        asked.push(`${url.searchParams.get("sort")}|${url.searchParams.get("cursor")}`);
        return url.searchParams.get("cursor") === null
          ? HttpResponse.json({ items: [item(1, "Chair")], next_cursor: "next" })
          : HttpResponse.json({
              items: [{ ...item(1, "Desk"), id: "0190d3a0-0000-7000-8000-0000000000cc" }],
              next_cursor: null,
            });
      }),
    );
    renderAt(`/o/${ORGANIZATION}/items`);
    const user = userEvent.setup();

    expect(await screen.findByRole("link", { name: "Chair" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show more items" }));
    expect(await screen.findByRole("link", { name: "Desk" })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Order"), "By title");
    await screen.findByRole("link", { name: "Chair" });

    expect(asked).toEqual(["-created_at|null", "-created_at|next", "title,-created_at|null"]);
  });

  it("says so when there are no items", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/items`, () =>
        HttpResponse.json({ items: [], next_cursor: null }),
      ),
    );
    renderAt(`/o/${ORGANIZATION}/items`);

    expect(await screen.findByText("This organization has no items yet.")).toBeInTheDocument();
  });
});

describe("the form that creates an item", () => {
  it("sends the fields with an idempotency key and opens the item", async () => {
    let seen: { body: unknown; key: string | null } | undefined;
    server.use(
      signedIn(),
      http.post(`*/api/orgs/${ORGANIZATION}/items`, async ({ request }) => {
        seen = { body: await request.json(), key: request.headers.get("Idempotency-Key") };
        return HttpResponse.json(item(1, "Chair", null), { status: 201 });
      }),
      http.get(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, () =>
        HttpResponse.json(item(1, "Chair", null)),
      ),
    );
    const router = renderAt(`/o/${ORGANIZATION}/items/new`);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Title"), "Chair");
    await user.click(screen.getByRole("button", { name: "Create the item" }));

    expect(await screen.findByRole("button", { name: "Save the item" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/o/${ORGANIZATION}/items/${ITEM}`);
    expect(seen?.body).toEqual({ title: "Chair" });
    expect(seen?.key).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("tells a refused title", async () => {
    server.use(
      signedIn(),
      http.post(`*/api/orgs/${ORGANIZATION}/items`, () => problem(422, "validation_failed")),
    );
    renderAt(`/o/${ORGANIZATION}/items/new`);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Title"), " ");
    await user.click(screen.getByRole("button", { name: "Create the item" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a title of 1 to 200");
  });
});

describe("the form that edits an item", () => {
  it("sends the version it displayed, and the next edit sends the one it got back", async () => {
    const sent: (string | null)[] = [];
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, () =>
        HttpResponse.json(item(3 + sent.length)),
      ),
      http.patch(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, async ({ request }) => {
        sent.push(request.headers.get("If-Match"));
        const body = (await request.json()) as { title: string };
        return HttpResponse.json(item(3 + sent.length, body.title));
      }),
    );
    renderAt(`/o/${ORGANIZATION}/items/${ITEM}`);
    const user = userEvent.setup();

    const title = await screen.findByLabelText("Title");
    await user.clear(title);
    await user.type(title, "Stool");
    await user.click(screen.getByRole("button", { name: "Save the item" }));
    expect(await screen.findByRole("status")).toHaveTextContent("The item was saved.");
    await user.click(screen.getByRole("button", { name: "Save the item" }));
    await waitFor(() => expect(sent).toHaveLength(2));

    expect(sent).toEqual(['"3"', '"4"']);
  });

  it("clears the description when it is emptied", async () => {
    let body: unknown;
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, () => HttpResponse.json(item(1))),
      http.patch(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(item(2, "Chair", null));
      }),
    );
    renderAt(`/o/${ORGANIZATION}/items/${ITEM}`);
    const user = userEvent.setup();

    await user.clear(await screen.findByLabelText("Description"));
    await user.click(screen.getByRole("button", { name: "Save the item" }));
    await screen.findByRole("status");

    expect(body).toEqual({ title: "Chair", description: null });
  });

  it("offers to reload when the item was changed elsewhere", async () => {
    let reads = 0;
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, () => {
        reads += 1;
        return HttpResponse.json(reads === 1 ? item(1) : item(2, "Bench"));
      }),
      http.patch(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, () =>
        problem(412, "precondition_failed"),
      ),
    );
    renderAt(`/o/${ORGANIZATION}/items/${ITEM}`);
    const user = userEvent.setup();

    await screen.findByLabelText("Title");
    await user.click(screen.getByRole("button", { name: "Save the item" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Someone else changed this item");
    await user.click(screen.getByRole("button", { name: "Reload" }));

    expect(await screen.findByDisplayValue("Bench")).toBeInTheDocument();
  });

  it("deletes the item with its version after a confirmation, and goes back to the list", async () => {
    let match: string | null = null;
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, () => HttpResponse.json(item(2))),
      http.delete(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, ({ request }) => {
        match = request.headers.get("If-Match");
        return new HttpResponse(null, { status: 204 });
      }),
      http.get(`*/api/orgs/${ORGANIZATION}/items`, () =>
        HttpResponse.json({ items: [], next_cursor: null }),
      ),
    );
    const router = renderAt(`/o/${ORGANIZATION}/items/${ITEM}`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Delete the item" }));
    expect(match).toBeNull();
    await user.click(screen.getByRole("button", { name: "Yes, delete it" }));

    expect(await screen.findByText("This organization has no items yet.")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/o/${ORGANIZATION}/items`);
    expect(match).toBe('"2"');
  });

  it("says so when the item does not exist", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}/items/${ITEM}`, () => problem(404, "not_found")),
    );
    renderAt(`/o/${ORGANIZATION}/items/${ITEM}`);

    expect(await screen.findByRole("alert")).toHaveTextContent("This item does not exist");
  });
});
