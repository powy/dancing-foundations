import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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
const METHODS = "*/api/account/sign-in-methods";
const PASSWORD_METHOD = {
  id: "0190d3a0-0000-7000-8000-000000000012",
  kind: "password",
  issuer: null,
};
const PROVIDER_METHOD = {
  id: "0190d3a0-0000-7000-8000-000000000011",
  kind: "provider",
  issuer: "https://idp.example.org",
};

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  // The profile page reads the profile, and where the data export stands: by default, no name was
  // given and no export was asked for. The forms that ask for a proof of identity read the sign-in
  // methods: by default, there is a password.
  server.use(
    http.get("*/api/account/profile", () => HttpResponse.json({ display_name: null, version: 1 })),
    http.get(METHODS, () => HttpResponse.json({ methods: [PASSWORD_METHOD] })),
    http.get(EXPORT, () =>
      HttpResponse.json(
        { status: 404, code: "not_found", errors: [], params: {} },
        { status: 404 },
      ),
    ),
  );
});

afterEach(() => vi.unstubAllGlobals());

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

  it("submits a password made of spaces as it was typed", async () => {
    const bodies: unknown[] = [];
    server.use(
      signedIn(),
      http.post("*/api/auth/reauthenticate", async ({ request }) => {
        bodies.push(await request.json());
        return problem(403, { code: "incorrect_password" });
      }),
    );
    renderPage("/account/profile");

    await userEvent.type(
      await screen.findByLabelText("Your password, to confirm the deletion"),
      " ".repeat(15),
    );
    await userEvent.click(screen.getByRole("button", { name: "Delete my account" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("The password is not right.");
    expect(bodies).toEqual([{ password: " ".repeat(15) }]);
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

describe("proving one's identity without a password", () => {
  const CODE = "12345678";
  const ASK = "*/api/auth/reauthenticate/code";
  const COMPLETE = "*/api/auth/reauthenticate/code/complete";
  const noPassword = () =>
    http.get(METHODS, () => HttpResponse.json({ methods: [PROVIDER_METHOD] }));
  const codeSent = () => http.post(ASK, () => new HttpResponse(null, { status: 202 }));

  // The part of the page that deletes the account: other forms may offer a code too.
  async function deletionForm() {
    const button = await screen.findByRole("button", { name: "Delete my account" });
    return within(button.closest("form") as HTMLElement);
  }

  async function askForCode() {
    const form = await deletionForm();
    await userEvent.click(await form.findByRole("button", { name: "Send me a code" }));
    return form;
  }

  async function deleteWith(code: string) {
    const form = await askForCode();
    await userEvent.type(await form.findByLabelText("Code from the email"), code);
    await userEvent.click(form.getByRole("button", { name: "Delete my account" }));
    return form;
  }

  it("sends a code, then deletes the account with it, and never asks for a password", async () => {
    const calls: unknown[] = [];
    server.use(
      signedIn(),
      noPassword(),
      http.post(ASK, async ({ request }) => {
        calls.push(["ask", await request.json()]);
        return new HttpResponse(null, { status: 202 });
      }),
      http.post(COMPLETE, async ({ request }) => {
        calls.push(["complete", await request.json()]);
        return new HttpResponse(null, { status: 204 });
      }),
      http.post("*/api/account/delete", () => {
        calls.push(["delete"]);
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderPage("/account/profile");

    const form = await askForCode();
    expect(await form.findByRole("status")).toHaveTextContent("A code is on its way");
    expect(form.queryByLabelText(/password/i)).not.toBeInTheDocument();
    expect(form.getByRole("button", { name: "Delete my account" })).toBeDisabled();
    // Typed as an email may show it: the spaces do not count.
    await userEvent.type(form.getByLabelText("Code from the email"), "1234 5678 ");
    await userEvent.click(form.getByRole("button", { name: "Delete my account" }));

    expect(await screen.findByText(/Your account is being deleted/)).toBeInTheDocument();
    expect(calls).toEqual([["ask", { language: "en" }], ["complete", { code: CODE }], ["delete"]]);
  });

  it.each([
    ["the API refuses", CODE],
    ["without its 8 digits", "1234"],
  ])("says so when the code is one %s, and deletes nothing", async (_reason, code) => {
    const deletions: string[] = [];
    server.use(
      signedIn(),
      noPassword(),
      codeSent(),
      http.post(COMPLETE, async ({ request }) =>
        ((await request.json()) as { code: string }).code === CODE
          ? problem(403, { code: "incorrect_code" })
          : problem(422, { code: "validation_failed" }),
      ),
      http.post("*/api/account/delete", () => {
        deletions.push("delete");
        return new HttpResponse(null, { status: 202 });
      }),
    );
    renderPage("/account/profile");

    const form = await deleteWith(code);

    expect(await form.findByRole("alert")).toHaveTextContent("This code is wrong or has expired.");
    expect(form.getByRole("button", { name: "Send me a new code" })).toBeEnabled();
    expect(deletions).toEqual([]);
  });

  it("says to wait when too many codes were tried", async () => {
    server.use(
      signedIn(),
      noPassword(),
      codeSent(),
      http.post(COMPLETE, () => problem(429, { code: "too_many_requests" })),
    );
    renderPage("/account/profile");

    const form = await deleteWith(CODE);

    expect(await form.findByRole("alert")).toHaveTextContent("Too many attempts. Wait");
  });

  it("says to wait when too many codes were asked for", async () => {
    let asked = 0;
    server.use(
      signedIn(),
      noPassword(),
      http.post(ASK, () => {
        asked += 1;
        return asked === 1
          ? new HttpResponse(null, { status: 202 })
          : problem(429, { code: "too_many_requests" });
      }),
    );
    renderPage("/account/profile");

    const form = await askForCode();
    await userEvent.click(await form.findByRole("button", { name: "Send me a new code" }));

    expect(await form.findByRole("alert")).toHaveTextContent("Too many attempts. Wait");
  });

  it("does not submit an accepted code again when the action itself was refused", async () => {
    const calls: string[] = [];
    server.use(
      signedIn(),
      noPassword(),
      codeSent(),
      http.post(COMPLETE, () => {
        calls.push("complete");
        return new HttpResponse(null, { status: 204 });
      }),
      http.post("*/api/account/delete", () => {
        calls.push("delete");
        return calls.length === 2
          ? problem(409, { code: "conflict" })
          : new HttpResponse(null, { status: 202 });
      }),
    );
    renderPage("/account/profile");

    const form = await deleteWith(CODE);
    expect(await form.findByRole("alert")).toHaveTextContent("only owner of an organization");
    await userEvent.click(form.getByRole("button", { name: "Delete my account" }));

    expect(await screen.findByText(/Your account is being deleted/)).toBeInTheDocument();
    expect(calls).toEqual(["complete", "delete", "delete"]);
  });

  it("takes a new code when the proof has become too old", async () => {
    const calls: string[] = [];
    server.use(
      signedIn(),
      noPassword(),
      codeSent(),
      http.post(COMPLETE, () => {
        calls.push("complete");
        return new HttpResponse(null, { status: 204 });
      }),
      http.post("*/api/account/delete", () => {
        calls.push("delete");
        return calls.length === 2
          ? problem(403, { code: "reauthentication_required" })
          : new HttpResponse(null, { status: 202 });
      }),
    );
    renderPage("/account/profile");

    const form = await deleteWith(CODE);
    expect(await form.findByRole("alert")).toHaveTextContent("This code is wrong or has expired.");
    await userEvent.click(form.getByRole("button", { name: "Send me a new code" }));
    const field = await form.findByLabelText("Code from the email");
    await userEvent.clear(field);
    await userEvent.type(field, "87654321");
    await userEvent.click(form.getByRole("button", { name: "Delete my account" }));

    expect(await screen.findByText(/Your account is being deleted/)).toBeInTheDocument();
    expect(calls).toEqual(["complete", "delete", "complete", "delete"]);
  });

  it("changes the address with a code when the proof of identity is old", async () => {
    let proven = false;
    server.use(
      signedIn(),
      noPassword(),
      codeSent(),
      http.post(COMPLETE, () => {
        proven = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.post("*/api/auth/email-change", () =>
        proven
          ? new HttpResponse(null, { status: 202 })
          : problem(403, { code: "reauthentication_required" }),
      ),
    );
    renderPage("/account/profile");

    const field = await screen.findByLabelText("New email address");
    const form = within(field.closest("form") as HTMLElement);
    await userEvent.type(field, "ada@example.org");
    await userEvent.click(form.getByRole("button", { name: "Send me a confirmation link" }));
    await userEvent.click(await form.findByRole("button", { name: "Send me a code" }));
    expect(form.queryByText(/enter your password again/)).not.toBeInTheDocument();
    await userEvent.type(await form.findByLabelText("Code from the email"), CODE);
    await userEvent.click(form.getByRole("button", { name: "Send me a confirmation link" }));

    expect(await screen.findByText(/an email with a link is on its way/)).toBeInTheDocument();
  });

  it("offers a code before the download of the archive", async () => {
    server.use(
      signedIn(),
      noPassword(),
      codeSent(),
      http.post(COMPLETE, () => problem(403, { code: "incorrect_code" })),
      http.get(EXPORT, () =>
        HttpResponse.json({
          state: "ready",
          requested_at: "2026-12-21T10:00:00.000000Z",
          expires_at: "2026-12-28T10:00:00.000000Z",
          size_bytes: 2048,
        }),
      ),
    );
    renderPage("/account/profile");

    const button = await screen.findByRole("button", { name: "Download my archive" });
    const form = within(button.closest("form") as HTMLElement);
    await userEvent.click(await form.findByRole("button", { name: "Send me a code" }));
    await userEvent.type(await form.findByLabelText("Code from the email"), CODE);
    await userEvent.click(button);

    expect(await form.findByRole("alert")).toHaveTextContent("This code is wrong or has expired.");
  });

  it("downloads the archive with a code, and asks for a new one the next time", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { href: "http://localhost/", assign });
    server.use(
      signedIn(),
      noPassword(),
      codeSent(),
      http.post(COMPLETE, () => new HttpResponse(null, { status: 204 })),
      http.get(EXPORT, () =>
        HttpResponse.json({
          state: "ready",
          requested_at: "2026-12-21T10:00:00.000000Z",
          expires_at: "2026-12-28T10:00:00.000000Z",
          size_bytes: 2048,
        }),
      ),
    );
    renderPage("/account/profile");

    const button = await screen.findByRole("button", { name: "Download my archive" });
    const form = within(button.closest("form") as HTMLElement);
    await userEvent.click(await form.findByRole("button", { name: "Send me a code" }));
    await userEvent.type(await form.findByLabelText("Code from the email"), CODE);
    await userEvent.click(button);

    expect(await form.findByRole("button", { name: "Send me a code" })).toBeEnabled();
    expect(assign).toHaveBeenCalledExactlyOnceWith("/api/account/export/download");
    expect(form.queryByLabelText("Code from the email")).not.toBeInTheDocument();
    expect(button).toBeDisabled();
  });

  it.each(["asking for", "submitting"])(
    "asks for the password when %s a code shows the account now has one",
    async (moment) => {
      let hasPassword = false;
      const refuse = () => {
        hasPassword = true;
        return problem(403, { code: "password_required" });
      };
      server.use(
        signedIn(),
        http.get(METHODS, () =>
          HttpResponse.json({ methods: [hasPassword ? PASSWORD_METHOD : PROVIDER_METHOD] }),
        ),
        http.post(ASK, () =>
          moment === "asking for" ? refuse() : new HttpResponse(null, { status: 202 }),
        ),
        http.post(COMPLETE, refuse),
      );
      renderPage("/account/profile");

      const form = moment === "asking for" ? await askForCode() : await deleteWith(CODE);

      expect(
        await form.findByLabelText("Your password, to confirm the deletion"),
      ).toBeInTheDocument();
      expect(form.queryByRole("alert")).not.toBeInTheDocument();
      expect(form.getByRole("button", { name: "Delete my account" })).toBeDisabled();
    },
  );

  it.each(["typed", "accepted"])(
    "does not take a code already %s for the password once the account has one",
    async (state) => {
      let hasPassword = false;
      server.use(
        signedIn(),
        http.get(METHODS, () =>
          HttpResponse.json({ methods: [hasPassword ? PASSWORD_METHOD : PROVIDER_METHOD] }),
        ),
        codeSent(),
        http.post(COMPLETE, () => new HttpResponse(null, { status: 204 })),
        http.post("*/api/account/delete", () => problem(409, { code: "conflict" })),
      );
      const queryClient = renderPage("/account/profile");
      const form = await askForCode();
      await userEvent.type(await form.findByLabelText("Code from the email"), CODE);
      if (state === "accepted") {
        await userEvent.click(form.getByRole("button", { name: "Delete my account" }));
        await form.findByRole("alert");
      }

      hasPassword = true;
      await queryClient.invalidateQueries({ queryKey: ["sign-in-methods"] });

      expect(await form.findByLabelText("Your password, to confirm the deletion")).toHaveValue("");
      expect(form.getByRole("button", { name: "Delete my account" })).toBeDisabled();
    },
  );

  it("submits no code while a new one is asked for, and asks for none while one is submitted", async () => {
    const waiting: (() => void)[] = [];
    const answer = async (status: number) => {
      await new Promise<void>((resolve) => waiting.push(resolve));
      return new HttpResponse(null, { status });
    };
    let asked = 0;
    server.use(
      signedIn(),
      noPassword(),
      http.post(ASK, () => {
        asked += 1;
        return asked === 1 ? new HttpResponse(null, { status: 202 }) : answer(202);
      }),
      http.post(COMPLETE, () => answer(204)),
      http.post("*/api/account/delete", () => new HttpResponse(null, { status: 202 })),
    );
    renderPage("/account/profile");
    const form = await askForCode();
    await userEvent.type(await form.findByLabelText("Code from the email"), CODE);
    const again = form.getByRole("button", { name: "Send me a new code" });
    const submit = form.getByRole("button", { name: "Delete my account" });

    await userEvent.click(again);
    await waitFor(() => expect(waiting).toHaveLength(1));
    expect(submit).toBeDisabled();
    waiting[0]?.();
    await waitFor(() => expect(again).toBeEnabled());

    await userEvent.type(form.getByLabelText("Code from the email"), CODE);
    await userEvent.click(submit);
    await waitFor(() => expect(waiting).toHaveLength(2));
    expect(again).toBeDisabled();
    waiting[1]?.();
    expect(await screen.findByText(/Your account is being deleted/)).toBeInTheDocument();
  });

  it("asks for neither when the sign-in methods cannot be read", async () => {
    server.use(
      signedIn(),
      http.get(METHODS, () => problem(500, { code: "internal_error" })),
    );
    renderPage("/account/profile");

    const form = await deletionForm();

    expect(await form.findByRole("alert")).toHaveTextContent("Something went wrong.");
    expect(form.queryByLabelText(/password/i)).not.toBeInTheDocument();
    expect(form.getByRole("button", { name: "Delete my account" })).toBeDisabled();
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
