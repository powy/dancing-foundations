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
import { CompleteSignUpPage, tokenOfFragment } from "./complete-sign-up-page";
import { SignInPage } from "./sign-in-page";
import { SignOutPage } from "./sign-out-page";
import { SignUpPage } from "./sign-up-page";

// What the tests type in the field of the secret.
const PHRASE = "a long enough phrase";

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  window.history.replaceState(null, "", "/");
});

const PAGES = {
  "/signup": SignUpPage,
  "/signup/complete": CompleteSignUpPage,
  "/sign-in": SignInPage,
  "/sign-out": SignOutPage,
};

// The page sits in a small router of its own, since it links to other pages.
function renderPage(path: keyof typeof PAGES) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const rootRoute = createRootRoute();
  const routeTree = rootRoute.addChildren([
    createRoute({ getParentRoute: () => rootRoute, path: "/", component: () => null }),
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
}

const problem = (status: number, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ status, errors: [], params: {}, request_id: null, ...extra }, { status });

describe("the sign-up page", () => {
  it("asks for a link and says the same thing whatever the address", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post("*/api/auth/sign-up", async ({ request }) => {
        bodies.push(await request.json());
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderPage("/signup");

    await userEvent.type(await screen.findByLabelText("Email address"), "ada@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Send me the link" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "an email with a link is on its way",
    );
    expect(bodies).toEqual([{ email: "ada@example.com", language: "en" }]);
  });

  it("shows the refusal of an address that is not one", async () => {
    server.use(http.post("*/api/auth/sign-up", () => problem(422)));
    renderPage("/signup");

    await userEvent.type(await screen.findByLabelText("Email address"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Send me the link" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a valid email address.");
  });
});

describe("the completion page", () => {
  it("reads the token of the fragment and creates the account", async () => {
    window.history.replaceState(null, "", "/signup/complete#token=abc123");
    const bodies: unknown[] = [];
    server.use(
      http.post("*/api/auth/sign-up/complete", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ account_id: "1", email: "ada@example.com" }, { status: 201 });
      }),
    );
    renderPage("/signup/complete");

    await userEvent.type(await screen.findByLabelText("Password"), PHRASE);
    await userEvent.click(screen.getByLabelText("I accept the terms of use"));
    await userEvent.click(screen.getByRole("button", { name: "Create my account" }));

    expect(await screen.findByRole("status")).toHaveTextContent("signed in as ada@example.com");
    expect(bodies).toEqual([{ token: "abc123", password: PHRASE, terms_version: "1" }]);
    expect(window.location.hash).toBe("");
  });

  it("explains a password that is too short, with the minimum the API gave", async () => {
    window.history.replaceState(null, "", "/signup/complete#token=abc123");
    server.use(
      http.post("*/api/auth/sign-up/complete", () =>
        problem(422, {
          errors: [
            {
              code: "string_too_short",
              location: ["body", "password"],
              params: { min_length: 12 },
            },
          ],
        }),
      ),
    );
    renderPage("/signup/complete");

    await userEvent.type(await screen.findByLabelText("Password"), "short");
    await userEvent.click(screen.getByLabelText("I accept the terms of use"));
    await userEvent.click(screen.getByRole("button", { name: "Create my account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("at least 12 characters");
  });

  it("says a used or expired link is not valid, and offers a new one", async () => {
    window.history.replaceState(null, "", "/signup/complete#token=old");
    server.use(http.post("*/api/auth/sign-up/complete", () => problem(400)));
    renderPage("/signup/complete");

    await userEvent.type(await screen.findByLabelText("Password"), PHRASE);
    await userEvent.click(screen.getByLabelText("I accept the terms of use"));
    await userEvent.click(screen.getByRole("button", { name: "Create my account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("not valid any more");
    expect(screen.getByRole("link", { name: "Ask for a new link" })).toBeInTheDocument();
  });

  it("asks for the link when the address holds none", async () => {
    renderPage("/signup/complete");

    expect(await screen.findByRole("alert")).toHaveTextContent("needs the link from your email");
  });

  it("reads a token from a fragment, and only a token that is there", () => {
    expect(tokenOfFragment("#token=a-b_c")).toBe("a-b_c");
    expect(tokenOfFragment("#other=1")).toBeUndefined();
    expect(tokenOfFragment("#token=")).toBeUndefined();
    expect(tokenOfFragment("")).toBeUndefined();
  });
});

describe("the sign-in page", () => {
  it("signs in and offers to sign out", async () => {
    server.use(
      http.post("*/api/auth/sign-in", () =>
        HttpResponse.json({ account_id: "1", email: "ada@example.com" }),
      ),
    );
    renderPage("/sign-in");

    await userEvent.type(await screen.findByLabelText("Email address"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), PHRASE);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("status")).toHaveTextContent("signed in as ada@example.com");
    expect(screen.getByRole("link", { name: "sign out" })).toBeInTheDocument();
  });

  it("shows one refusal for every reason", async () => {
    server.use(http.post("*/api/auth/sign-in", () => problem(401)));
    renderPage("/sign-in");

    await userEvent.type(await screen.findByLabelText("Email address"), "ada@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "not it");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The email address or the password is wrong.",
    );
  });
});

describe("the sign-out page", () => {
  it("signs out", async () => {
    server.use(http.post("*/api/auth/sign-out", () => new HttpResponse(null, { status: 204 })));
    renderPage("/sign-out");

    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));

    expect(await screen.findByRole("status")).toHaveTextContent("You are signed out.");
  });
});
