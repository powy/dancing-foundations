import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { client, type ProfileResponse } from "@/lib/api";
import { server } from "../../../tests/server";
import { ProfilePage } from "./profile-page";

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  server.use(
    http.get("*/api/account/export", () => problem(404, "not_found")),
    // The page also asks for a proof of identity, by password here, before it deletes the account.
    http.get("*/api/account/sign-in-methods", () =>
      HttpResponse.json({
        methods: [
          {
            id: "0190d3a0-0000-7000-8000-000000000012",
            kind: "password",
            issuer: null,
            linked_at: "2026-12-01T08:00:00Z",
          },
        ],
      }),
    ),
  );
});

const problem = (status: number, code: string) =>
  HttpResponse.json({ status, code, errors: [], params: {}, request_id: null }, { status });

// An API that holds the profile: it refuses a change made from another version, as the real one
// does, and records each change with the version it was made from.
function holdsProfile(
  initial: Partial<ProfileResponse> = {},
  accountId = "0190d3a0-0000-7000-8000-000000000001",
) {
  let stored: ProfileResponse = { display_name: null, version: 1, ...initial };
  const changes: { ifMatch: string | null; body: unknown }[] = [];
  server.use(
    http.get("*/api/account", () =>
      HttpResponse.json({
        id: accountId,
        email: "ada@example.com",
        email_verified: true,
        display_name: stored.display_name,
        default_organization_id: "0190d3a0-0000-7000-8000-0000000000cc",
      }),
    ),
    http.get("*/api/account/profile", () => HttpResponse.json(stored)),
    http.patch("*/api/account/profile", async ({ request }) => {
      const body = (await request.json()) as { display_name: string | null };
      const ifMatch = request.headers.get("If-Match");
      changes.push({ ifMatch, body });
      if (ifMatch !== `"${stored.version}"`) {
        return problem(412, "precondition_failed");
      }
      stored = { display_name: body.display_name?.trim() ?? null, version: stored.version + 1 };
      return HttpResponse.json(stored);
    }),
  );
  return {
    changes,
    changeElsewhere: (name: string) => {
      stored = { display_name: name, version: stored.version + 1 };
    },
  };
}

// What was read stays fresh as long as in the application (`src/query-client.ts`).
const newQueryClient = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });

function openProfile(queryClient = newQueryClient()) {
  const rootRoute = createRootRoute();
  const router = createRouter({
    routeTree: rootRoute.addChildren([
      createRoute({
        getParentRoute: () => rootRoute,
        path: "/account/profile",
        component: ProfilePage,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: ["/account/profile"] }),
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return queryClient;
}

const nameField = () => screen.findByLabelText("Name");
const save = () => userEvent.click(screen.getByRole("button", { name: "Save my name" }));

async function rename(name: string) {
  await userEvent.clear(await nameField());
  await userEvent.type(await nameField(), name);
  await save();
}

describe("the name on the profile page", () => {
  it("gives a first name to an account that has none, and shows it", async () => {
    const { changes } = holdsProfile();
    openProfile();
    expect(await nameField()).toHaveValue("");
    expect(screen.getByText(/^The members of your organizations see this name\./)).toBeVisible();

    await rename("  Ada Lovelace ");

    expect(await screen.findByRole("status")).toHaveTextContent("Your name is saved.");
    expect(changes).toEqual([{ ifMatch: '"1"', body: { display_name: "Ada Lovelace" } }]);
    expect(await nameField()).toHaveValue("Ada Lovelace");
    expect(await screen.findByText("Name: Ada Lovelace")).toBeInTheDocument();
  });

  it("changes the name again from the version the last change gave", async () => {
    const { changes } = holdsProfile({ display_name: "Ada", version: 4 });
    openProfile();
    expect(await nameField()).toHaveValue("Ada");

    await rename("Grace");
    await screen.findByRole("status");
    await rename("Edith");

    await waitFor(() => expect(changes.map(({ ifMatch }) => ifMatch)).toEqual(['"4"', '"5"']));
    expect(await screen.findByText("Name: Edith")).toBeInTheDocument();
  });

  it("clears the name with a null when the field is emptied", async () => {
    const { changes } = holdsProfile({ display_name: "Ada" });
    openProfile();

    await userEvent.clear(await nameField());
    await save();

    expect(await screen.findByRole("status")).toHaveTextContent("Your name is saved.");
    expect(changes).toEqual([{ ifMatch: '"1"', body: { display_name: null } }]);
    expect(await screen.findByText("You have not given a name yet.")).toBeInTheDocument();
  });

  it("sends nothing when the name was not changed", async () => {
    const { changes } = holdsProfile({ display_name: "Ada" });
    openProfile();
    await nameField();

    await save();

    expect(await screen.findByRole("status")).toHaveTextContent("Your name is saved.");
    expect(changes).toEqual([]);
  });

  it("does not call a name saved once another one is typed", async () => {
    holdsProfile();
    openProfile();
    await rename("Ada");
    await screen.findByRole("status");

    await userEvent.type(await nameField(), " L");

    expect(screen.queryByRole("status")).toBeNull();
  });

  it("marks what other pages read as old once the name is saved", async () => {
    holdsProfile();
    const queryClient = newQueryClient();
    // As the list of an organization's members, read before.
    queryClient.setQueryData(["members"], []);
    openProfile(queryClient);

    await rename("Ada");
    await screen.findByRole("status");

    expect(queryClient.getQueryState(["members"])?.isInvalidated).toBe(true);
  });

  it("never overwrites a change made elsewhere, and shows it once reloaded", async () => {
    const profile = holdsProfile({ display_name: "Ada" });
    const queryClient = openProfile();
    await nameField();
    profile.changeElsewhere("Grace");
    // As when the window gets the focus back: what is read again does not move the form's version.
    await queryClient.refetchQueries();

    await rename("Edith");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your name was changed somewhere else.");
    expect(await nameField()).toHaveValue("Edith");
    await userEvent.click(within(alert).getByRole("button", { name: "Reload" }));
    await waitFor(async () => expect(await nameField()).toHaveValue("Grace"));
    expect(screen.queryByRole("alert")).toBeNull();

    await rename("Edith");
    await screen.findByRole("status");
    expect(profile.changes.map(({ ifMatch }) => ifMatch)).toEqual(['"1"', '"2"']);
  });

  it("starts from a fresh reading when the page is opened again", async () => {
    const profile = holdsProfile({ display_name: "Ada" });
    const queryClient = openProfile();
    await nameField();

    cleanup();
    profile.changeElsewhere("Grace");
    openProfile(queryClient);

    expect(await nameField()).toHaveValue("Grace");
  });

  it("starts again from the other account's name when the account changes", async () => {
    const first = holdsProfile({ display_name: "Ada" });
    const queryClient = openProfile();
    await userEvent.type(await nameField(), " Lovelace");

    // As when another account signs in from another tab, then this one gets the focus back.
    const second = holdsProfile({ display_name: "Grace" }, "0190d3a0-0000-7000-8000-000000000002");
    await queryClient.refetchQueries({ queryKey: ["account"] });

    await waitFor(async () => expect(await nameField()).toHaveValue("Grace"));
    expect([...first.changes, ...second.changes]).toEqual([]);
  });

  it("keeps the name typed when reading again fails", async () => {
    const profile = holdsProfile({ display_name: "Ada" });
    const queryClient = openProfile();
    await nameField();
    profile.changeElsewhere("Grace");
    await rename("Edith");
    const alert = await screen.findByRole("alert");

    server.use(http.get("*/api/account/profile", () => problem(503, "service_unavailable")));
    await userEvent.click(within(alert).getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));

    expect(await nameField()).toHaveValue("Edith");
    expect(screen.getByRole("alert")).toHaveTextContent("changed somewhere else");
  });

  it.each([
    [422, "validation_failed", "Enter a name of at most 100 characters."],
    [503, "service_unavailable", "Something went wrong. Try again."],
  ])("keeps the name typed and says so when saving answers %i", async (status, code, sentence) => {
    holdsProfile();
    server.use(http.patch("*/api/account/profile", () => problem(status, code)));
    openProfile();

    await rename("Ada");

    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    expect(await nameField()).toHaveValue("Ada");
  });

  it("says so when the profile cannot be read, and leaves the rest of the page", async () => {
    holdsProfile();
    server.use(http.get("*/api/account/profile", () => problem(503, "service_unavailable")));
    openProfile();

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong. Try again.");
    expect(screen.queryByRole("button", { name: "Save my name" })).toBeNull();
    expect(screen.getByLabelText("New email address")).toBeInTheDocument();
  });
});
