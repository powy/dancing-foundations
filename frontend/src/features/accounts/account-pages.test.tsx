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
import { server } from "../../../tests/server";
import { ProfilePage } from "./profile-page";
import { SignInMethodsPage } from "./sign-in-methods-page";

const PERSONAL = "0190d3a0-0000-7000-8000-0000000000cc";
// What the tests type in the field of the secret.
const PHRASE = "a long enough phrase";

const PAGES = {
  "/account/profile": ProfilePage,
  "/account/sign-in-methods": SignInMethodsPage,
};

const EXPORT = "*/api/account/export";

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  // The profile page reads the profile, and where the data export stands: by default, no name was
  // given and no export was asked for.
  server.use(
    http.get("*/api/account/profile", () => HttpResponse.json({ display_name: null, version: 1 })),
    http.get(EXPORT, () =>
      HttpResponse.json(
        { status: 404, code: "not_found", errors: [], params: {} },
        { status: 404 },
      ),
    ),
  );
});

function renderPage(path: keyof typeof PAGES) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const rootRoute = createRootRoute();
  const routeTree = rootRoute.addChildren([
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: () => null }),
    createRoute({ getParentRoute: () => rootRoute, path: "/sign-in", component: () => null }),
    ...Object.entries(PAGES).map(([pagePath, component]) =>
      createRoute({ getParentRoute: () => rootRoute, path: pagePath, component }),
    ),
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
  return queryClient;
}

const ACCOUNT = {
  id: "0190d3a0-0000-7000-8000-000000000001",
  email: "ada@example.com",
  email_verified: true,
  display_name: null,
  default_organization_id: PERSONAL,
};

const problem = (status: number, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ status, errors: [], params: {}, request_id: null, ...extra }, { status });

const signedIn = () => http.get("*/api/account", () => HttpResponse.json(ACCOUNT));
const signedOut = () => http.get("*/api/account", () => problem(401, { code: "unauthenticated" }));

describe("the profile page", () => {
  it("shows the address and says there is no name yet", async () => {
    server.use(signedIn());
    renderPage("/account/profile");

    expect(await screen.findByText("Email address: ada@example.com")).toBeInTheDocument();
    expect(screen.getByText("You have not given a name yet.")).toBeInTheDocument();
  });

  it("invites a visitor with no session to sign in", async () => {
    server.use(signedOut());
    renderPage("/account/profile");

    expect(await screen.findByRole("status")).toHaveTextContent("You are not signed in.");
    expect(screen.getByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });

  it("asks for a change of address and says a link is on its way", async () => {
    const bodies: unknown[] = [];
    server.use(
      signedIn(),
      http.post("*/api/auth/email-change", async ({ request }) => {
        bodies.push(await request.json());
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderPage("/account/profile");

    await userEvent.type(await screen.findByLabelText("New email address"), "ada@example.org");
    await userEvent.click(screen.getByRole("button", { name: "Send me a confirmation link" }));

    expect(await screen.findByRole("status")).toHaveTextContent("a link is on its way");
    expect(bodies).toEqual([{ email: "ada@example.org", language: "en" }]);
  });

  it("asks for the password again when the proof of identity is old, then retries", async () => {
    const calls: string[] = [];
    server.use(
      signedIn(),
      http.post("*/api/auth/email-change", () => {
        calls.push("email-change");
        return calls.length === 1
          ? problem(403, { code: "reauthentication_required" })
          : new HttpResponse(null, { status: 202 });
      }),
      http.post("*/api/auth/reauthenticate", async ({ request }) => {
        calls.push(`reauthenticate ${JSON.stringify(await request.json())}`);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderPage("/account/profile");

    await userEvent.type(await screen.findByLabelText("New email address"), "ada@example.org");
    await userEvent.click(screen.getByRole("button", { name: "Send me a confirmation link" }));
    await userEvent.type(await screen.findByLabelText("Password"), PHRASE);
    await userEvent.click(screen.getByRole("button", { name: "Send me a confirmation link" }));

    expect(await screen.findByRole("status")).toHaveTextContent("a link is on its way");
    expect(calls).toEqual([
      "email-change",
      `reauthenticate ${JSON.stringify({ password: PHRASE })}`,
      "email-change",
    ]);
  });

  it("says when the password is not right", async () => {
    server.use(
      signedIn(),
      http.post("*/api/auth/email-change", () =>
        problem(403, { code: "reauthentication_required" }),
      ),
      http.post("*/api/auth/reauthenticate", () => problem(403, { code: "incorrect_password" })),
    );
    renderPage("/account/profile");

    await userEvent.type(await screen.findByLabelText("New email address"), "ada@example.org");
    await userEvent.click(screen.getByRole("button", { name: "Send me a confirmation link" }));
    await userEvent.type(await screen.findByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Send me a confirmation link" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The password is not right.");
  });

  it("signs out everywhere", async () => {
    let open = true;
    server.use(
      http.get("*/api/account", () =>
        open ? HttpResponse.json(ACCOUNT) : problem(401, { code: "unauthenticated" }),
      ),
      http.post("*/api/auth/sign-out-everywhere", () => {
        open = false;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const queryClient = renderPage("/account/profile");
    queryClient.setQueryData(["organization", "1"], "of the former session");

    await userEvent.click(await screen.findByRole("button", { name: "Sign out everywhere" }));

    expect(await screen.findByRole("status")).toHaveTextContent("signed out on every device");
    expect(queryClient.getQueryData(["organization", "1"])).toBeUndefined();
  });
});

describe("deleting the account", () => {
  const ask = async () => {
    const queryClient = renderPage("/account/profile");
    queryClient.setQueryData(["organization", "1"], "of the former session");
    await userEvent.type(
      await screen.findByLabelText("Your password, to confirm the deletion"),
      PHRASE,
    );
    await userEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    return queryClient;
  };

  it("asks for the password, then for the deletion, and says it started", async () => {
    const calls: string[] = [];
    server.use(
      signedIn(),
      http.post("*/api/auth/reauthenticate", () => {
        calls.push("reauthenticate");
        return new HttpResponse(null, { status: 204 });
      }),
      http.post("*/api/account/delete", () => {
        calls.push("delete");
        return new HttpResponse(null, { status: 202 });
      }),
    );

    const queryClient = await ask();

    expect(await screen.findByRole("status")).toHaveTextContent("being deleted");
    expect(queryClient.getQueryData(["organization", "1"])).toBeUndefined();
    expect(calls).toEqual(["reauthenticate", "delete"]);
  });

  it("asks for nothing when the password is not right", async () => {
    const calls: string[] = [];
    server.use(
      signedIn(),
      http.post("*/api/auth/reauthenticate", () => problem(403, { code: "incorrect_password" })),
      http.post("*/api/account/delete", () => {
        calls.push("delete");
        return new HttpResponse(null, { status: 202 });
      }),
    );

    await ask();

    expect(await screen.findByRole("alert")).toHaveTextContent("The password is not right.");
    expect(calls).toEqual([]);
  });

  it("says when the person is the only owner of an organization with other members", async () => {
    server.use(
      signedIn(),
      http.post("*/api/auth/reauthenticate", () => new HttpResponse(null, { status: 204 })),
      http.post("*/api/account/delete", () => problem(409, { code: "conflict" })),
    );

    await ask();

    expect(await screen.findByRole("alert")).toHaveTextContent("only owner of an organization");
  });
});

describe("the sign-in methods page", () => {
  const methods = (list: unknown[]) =>
    http.get("*/api/account/sign-in-methods", () => HttpResponse.json({ methods: list }));

  it("lists the password and the providers", async () => {
    server.use(
      signedIn(),
      methods([
        {
          id: "0190d3a0-0000-7000-8000-000000000011",
          kind: "provider",
          issuer: "https://idp.example.org",
        },
        { id: "0190d3a0-0000-7000-8000-000000000012", kind: "password", issuer: null },
      ]),
    );
    renderPage("/account/sign-in-methods");

    expect(await screen.findByText("Identity provider: https://idp.example.org")).toBeVisible();
    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "Identity provider: https://idp.example.org",
      "Password",
    ]);
  });

  it("sends the link to change the password to the account's address", async () => {
    const bodies: unknown[] = [];
    server.use(
      signedIn(),
      methods([{ id: "0190d3a0-0000-7000-8000-000000000012", kind: "password", issuer: null }]),
      http.post("*/api/auth/password-reset", async ({ request }) => {
        bodies.push(await request.json());
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderPage("/account/sign-in-methods");

    expect(await screen.findByText(/we send a link to ada@example.com/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Send me the link" }));

    expect(await screen.findByRole("status")).toHaveTextContent("a link is on its way");
    expect(bodies).toEqual([{ email: "ada@example.com", language: "en" }]);
  });

  it("offers to add a password to an account that has none", async () => {
    server.use(
      signedIn(),
      methods([
        {
          id: "0190d3a0-0000-7000-8000-000000000011",
          kind: "provider",
          issuer: "https://idp.example.org",
        },
      ]),
    );
    renderPage("/account/sign-in-methods");

    expect(await screen.findByText(/To add a password/)).toBeVisible();
  });

  it("invites a visitor with no session to sign in", async () => {
    server.use(signedOut());
    renderPage("/account/sign-in-methods");

    expect(await screen.findByRole("status")).toHaveTextContent("You are not signed in.");
  });
});

describe("the data export of the profile page", () => {
  it("offers an archive, shows it is being prepared, then offers the download", async () => {
    let state: "none" | "generating" | "ready" = "none";
    server.use(
      signedIn(),
      http.get(EXPORT, () =>
        state === "none"
          ? problem(404, { code: "not_found" })
          : HttpResponse.json({
              state,
              requested_at: "2026-12-21T10:00:00.000000Z",
              expires_at: state === "ready" ? "2026-12-28T10:00:00.000000Z" : null,
              size_bytes: state === "ready" ? 2048 : null,
            }),
      ),
      http.post(EXPORT, () => {
        state = "generating";
        return HttpResponse.json(
          {
            state: "generating",
            requested_at: "2026-12-21T10:00:00.000000Z",
            expires_at: null,
            size_bytes: null,
          },
          { status: 202 },
        );
      }),
    );
    renderPage("/account/profile");

    await userEvent.click(await screen.findByRole("button", { name: "Prepare my archive" }));

    expect(await screen.findByText(/Your archive is being prepared/)).toBeInTheDocument();
    state = "ready";
    expect(await screen.findByText(/Your archive is ready/, {}, { timeout: 4000 })).toBeVisible();
    expect(screen.getByRole("button", { name: "Download my archive" })).toBeDisabled();
  });

  it("asks for the password again before the download and refuses a wrong one", async () => {
    server.use(
      signedIn(),
      http.get(EXPORT, () =>
        HttpResponse.json({
          state: "ready",
          requested_at: "2026-12-21T10:00:00.000000Z",
          expires_at: "2026-12-28T10:00:00.000000Z",
          size_bytes: 2048,
        }),
      ),
      http.post("*/api/auth/reauthenticate", () => problem(403, { code: "incorrect_password" })),
    );
    renderPage("/account/profile");

    await userEvent.type(
      await screen.findByLabelText("Your password, to download the archive"),
      PHRASE,
    );
    await userEvent.click(screen.getByRole("button", { name: "Download my archive" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The password is not right.");
  });

  it("says so when the archive could not be made", async () => {
    let asked = false;
    server.use(
      signedIn(),
      http.get(EXPORT, () => problem(404, { code: "not_found" })),
      http.post(EXPORT, () => {
        asked = true;
        return HttpResponse.json(
          {
            state: "generating",
            requested_at: "2026-12-21T10:00:00.000000Z",
            expires_at: null,
            size_bytes: null,
          },
          { status: 202 },
        );
      }),
    );
    renderPage("/account/profile");

    await userEvent.click(await screen.findByRole("button", { name: "Prepare my archive" }));

    expect(
      await screen.findByText("Your archive could not be made. You can ask for it again."),
    ).toBeInTheDocument();
    expect(asked).toBe(true);
  });
});
