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
import { beforeEach, describe, expect, it } from "vitest";
import { client } from "@/lib/api";
import { server } from "../../../tests/server";
import { InvitationPage } from "./invitation-page";
import { MembersPage } from "./members-page";
import { OrganizationSettingsPage } from "./organization-settings-page";

const PERSONAL = "0190d3a0-0000-7000-8000-0000000000cc";
const ORGANIZATION = "0190d3a0-0000-7000-8000-0000000000aa";
const ADA = "0190d3a0-0000-7000-8000-000000000001";
const BOB = "0190d3a0-0000-7000-8000-000000000002";

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  window.history.replaceState(null, "", "/");
  // The forms that ask for a proof of identity read the sign-in methods.
  server.use(signInMethods("password"));
});

const signInMethods = (kind: "password" | "provider") =>
  http.get("*/api/account/sign-in-methods", () =>
    HttpResponse.json({
      methods: [
        {
          id: "0190d3a0-0000-7000-8000-000000000011",
          kind,
          issuer: kind === "provider" ? "https://idp.example.org" : null,
        },
      ],
    }),
  );

function renderPage(path: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const rootRoute = createRootRoute();
  const routeTree = rootRoute.addChildren([
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/",
      component: () => <p data-testid="start-page" />,
    }),
    createRoute({ getParentRoute: () => rootRoute, path: "/sign-in", component: () => null }),
    createRoute({ getParentRoute: () => rootRoute, path: "/invite", component: InvitationPage }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/o/$organizationId/settings",
      component: OrganizationSettingsPage,
    }),
    createRoute({
      getParentRoute: () => rootRoute,
      path: "/o/$organizationId/settings/members",
      component: MembersPage,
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

const problem = (status: number, extra: Record<string, unknown> = {}) =>
  HttpResponse.json({ status, errors: [], params: {}, request_id: null, ...extra }, { status });

const signedIn = () =>
  http.get("*/api/account", () =>
    HttpResponse.json({
      id: ADA,
      email: "ada@example.com",
      email_verified: true,
      display_name: null,
      default_organization_id: PERSONAL,
    }),
  );
const signedOut = () => http.get("*/api/account", () => problem(401, { code: "unauthenticated" }));

const MEMBERS_URL = `*/api/orgs/${ORGANIZATION}/members`;
const INVITATIONS_URL = `*/api/orgs/${ORGANIZATION}/invitations`;

const ada = {
  account_id: ADA,
  display_name: "Ada",
  email: "ada@example.com",
  role: "owner",
  joined_at: "2026-12-01T10:00:00.000000Z",
  can_change_role_to: [],
  can_remove: false,
};
const bob = {
  account_id: BOB,
  display_name: null,
  email: "bob@example.com",
  role: "member",
  joined_at: "2026-12-02T10:00:00.000000Z",
  can_change_role_to: ["owner", "admin", "member"],
  can_remove: true,
};
const invitation = {
  id: "0190d3a0-0000-7000-8000-0000000000bb",
  email: "eve@example.com",
  role: "member",
  invited_by: ADA,
  created_at: "2026-12-03T10:00:00.000000Z",
  expires_at: "2026-12-10T10:00:00.000000Z",
  expired: false,
  can_manage: true,
};

const membersPage = (items: object[], extra: Record<string, unknown> = {}) =>
  http.get(MEMBERS_URL, () =>
    HttpResponse.json({
      items,
      next_cursor: null,
      role: "owner",
      can_invite_roles: ["owner", "admin", "member"],
      ...extra,
    }),
  );
const invitationsPage = (items: object[]) =>
  http.get(INVITATIONS_URL, () => HttpResponse.json({ items, next_cursor: null }));

describe("the members page", () => {
  it("lists the members and the invitations, with the actions the API allows", async () => {
    server.use(signedIn(), membersPage([ada, bob]), invitationsPage([invitation]));
    renderPage(`/o/${ORGANIZATION}/settings/members`);

    expect(await screen.findByText("Ada")).toBeInTheDocument();
    expect(screen.getByText("bob@example.com")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove bob@example.com" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove Ada" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Role of Ada")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Role of bob@example.com")).toBeInTheDocument();
    expect(await screen.findByText("eve@example.com")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Send the invitation to eve@example.com again" }),
    ).toBeInTheDocument();
  });

  it("shows no form to invite and no action when the role allows nothing", async () => {
    server.use(
      signedIn(),
      membersPage(
        [
          { ...ada, role: "member" },
          { ...bob, can_change_role_to: [], can_remove: false },
        ],
        {
          role: "member",
          can_invite_roles: [],
        },
      ),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);

    // No invitations are asked for: no handler answers them, and the test would fail.
    expect(await screen.findByText("bob@example.com")).toBeInTheDocument();
    expect(screen.queryByText("Invitations waiting for an answer")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Email address")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Send .* again/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Revoke/ })).not.toBeInTheDocument();
  });

  it("changes a role, removes a member and reloads the list", async () => {
    let sent: unknown;
    let removed = false;
    server.use(
      signedIn(),
      http.get(MEMBERS_URL, () =>
        HttpResponse.json({
          items: removed ? [ada] : [ada, bob],
          next_cursor: null,
          role: "owner",
          can_invite_roles: ["member"],
        }),
      ),
      invitationsPage([]),
      http.patch(`${MEMBERS_URL}/${BOB}`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ account_id: BOB, role: "admin" });
      }),
      http.delete(`${MEMBERS_URL}/${BOB}`, () => {
        removed = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();

    await user.selectOptions(await screen.findByLabelText("Role of bob@example.com"), "admin");
    await user.click(screen.getByRole("button", { name: "Remove bob@example.com" }));

    await waitFor(() => expect(screen.queryByText("bob@example.com")).not.toBeInTheDocument());
    expect(sent).toEqual({ role: "admin" });
    expect(removed).toBe(true);
  });

  it("hides the invitations once the caller demoted themselves", async () => {
    let demoted = false;
    server.use(
      signedIn(),
      http.get(MEMBERS_URL, () =>
        HttpResponse.json({
          items: [
            demoted
              ? { ...ada, role: "member", can_change_role_to: [] }
              : { ...ada, can_change_role_to: ["owner", "admin", "member"] },
            { ...bob, role: "owner" },
          ],
          next_cursor: null,
          role: demoted ? "member" : "owner",
          can_invite_roles: demoted ? [] : ["owner", "admin", "member"],
        }),
      ),
      invitationsPage([invitation]),
      http.patch(`${MEMBERS_URL}/${ADA}`, () => {
        demoted = true;
        return HttpResponse.json({ account_id: ADA, role: "member" });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();

    expect(await screen.findByText("eve@example.com")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Role of Ada"), "member");

    await waitFor(() => expect(screen.queryByText("eve@example.com")).not.toBeInTheDocument());
    expect(screen.queryByLabelText("Email address")).not.toBeInTheDocument();
  });

  it("says when removing the last owner is refused", async () => {
    server.use(
      signedIn(),
      membersPage([ada, bob]),
      invitationsPage([]),
      http.delete(`${MEMBERS_URL}/${BOB}`, () => problem(409, { code: "conflict" })),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Remove bob@example.com" }));

    expect(await screen.findByText(/keeps at least one owner/)).toBeInTheDocument();
  });

  it("invites an address with a role, then sends again and revokes an invitation", async () => {
    let invited: unknown;
    const calls: string[] = [];
    server.use(
      signedIn(),
      membersPage([ada]),
      invitationsPage([invitation]),
      http.post(INVITATIONS_URL, async ({ request }) => {
        invited = await request.json();
        return HttpResponse.json({ ...invitation, id: "x" }, { status: 201 });
      }),
      http.post(`${INVITATIONS_URL}/${invitation.id}/resend`, () => {
        calls.push("resend");
        return HttpResponse.json(invitation);
      }),
      http.delete(`${INVITATIONS_URL}/${invitation.id}`, () => {
        calls.push("revoke");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Email address"), "new@example.com");
    await user.selectOptions(screen.getByLabelText("Role"), "admin");
    await user.click(screen.getByRole("button", { name: "Send the invitation" }));
    expect(await screen.findByText("The invitation was sent.")).toBeInTheDocument();
    expect(invited).toMatchObject({ email: "new@example.com", role: "admin" });

    await user.click(
      await screen.findByRole("button", { name: "Send the invitation to eve@example.com again" }),
    );
    expect(await screen.findByText("The invitation was sent again.")).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Revoke the invitation to eve@example.com" }),
    );
    await waitFor(() => expect(calls).toEqual(["resend", "revoke"]));
  });

  it("invites as a member by default, and says when an invitation already waits", async () => {
    let invited: unknown;
    server.use(
      signedIn(),
      membersPage([ada]),
      invitationsPage([]),
      http.post(INVITATIONS_URL, async ({ request }) => {
        invited = await request.json();
        return problem(409, { code: "conflict" });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Email address"), "eve@example.com");
    await user.click(screen.getByRole("button", { name: "Send the invitation" }));

    expect(await screen.findByText(/already waiting for this address/)).toBeInTheDocument();
    expect(invited).toMatchObject({ role: "member" });
  });

  it("sends an invitation retried unchanged with the same key, and the next one with a new key", async () => {
    const keys: Array<string | null> = [];
    server.use(
      signedIn(),
      membersPage([ada]),
      invitationsPage([]),
      http.post(INVITATIONS_URL, ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key"));
        // The first answer is lost on the way back; the second arrives.
        return keys.length === 1
          ? HttpResponse.error()
          : HttpResponse.json({ ...invitation, id: "x" }, { status: 201 });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Email address"), "new@example.com");
    await user.click(screen.getByRole("button", { name: "Send the invitation" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send the invitation" }));
    expect(await screen.findByText("The invitation was sent.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Email address"), "other@example.com");
    await user.click(screen.getByRole("button", { name: "Send the invitation" }));
    await waitFor(() => expect(keys).toHaveLength(3));

    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("sends a resend retried after a failure with the same key, and a new key once it was sent", async () => {
    const keys: Array<string | null> = [];
    server.use(
      signedIn(),
      membersPage([ada]),
      invitationsPage([invitation]),
      http.post(`${INVITATIONS_URL}/${invitation.id}/resend`, ({ request }) => {
        keys.push(request.headers.get("Idempotency-Key"));
        return keys.length === 1 ? HttpResponse.error() : HttpResponse.json(invitation);
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();
    const resend = await screen.findByRole("button", {
      name: "Send the invitation to eve@example.com again",
    });

    await user.click(resend);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await user.click(resend);
    expect(await screen.findByText("The invitation was sent again.")).toBeInTheDocument();
    await user.click(resend);
    await waitFor(() => expect(keys).toHaveLength(3));

    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });

  it("pages the members with the cursor", async () => {
    const cursors: Array<string | null> = [];
    server.use(
      signedIn(),
      invitationsPage([]),
      http.get(MEMBERS_URL, ({ request }) => {
        const cursor = new URL(request.url).searchParams.get("cursor");
        cursors.push(cursor);
        return HttpResponse.json({
          items: cursor === null ? [ada] : [bob],
          next_cursor: cursor === null ? "next" : null,
          role: "owner",
          can_invite_roles: [],
        });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Show more members" }));

    expect(await screen.findByText("bob@example.com")).toBeInTheDocument();
    expect(cursors).toEqual([null, "next"]);
    expect(screen.queryByRole("button", { name: "Show more members" })).not.toBeInTheDocument();
  });

  it("says when the organization is not the caller's", async () => {
    server.use(
      signedIn(),
      http.get(MEMBERS_URL, () => problem(404, { code: "not_found" })),
    );
    renderPage(`/o/${ORGANIZATION}/settings/members`);

    expect(await screen.findByText(/does not exist/)).toBeInTheDocument();
  });
});

describe("the invitation page", () => {
  const LINK = "/invite";
  const offer = {
    organization_name: "Acme",
    email: "ada@example.com",
    role: "admin",
    expires_at: "2026-12-10T10:00:00.000000Z",
  };

  function open(token: string) {
    window.history.replaceState(null, "", `/invite#token=${token}`);
    return renderPage(LINK);
  }

  it("shows what the link offers, accepts it and opens the organization", async () => {
    let lookedUp: unknown;
    let accepted: unknown;
    server.use(
      signedIn(),
      http.post("*/api/invitations/lookup", async ({ request }) => {
        lookedUp = await request.json();
        return HttpResponse.json(offer);
      }),
      http.post("*/api/invitations/accept", async ({ request }) => {
        accepted = await request.json();
        return HttpResponse.json({ organization_id: ORGANIZATION, role: "admin" });
      }),
      http.get(`*/api/orgs/${ORGANIZATION}`, () =>
        HttpResponse.json({
          id: ORGANIZATION,
          name: "Acme",
          is_personal: false,
          role: "admin",
          version: 1,
        }),
      ),
    );
    const router = open("secret");
    const user = userEvent.setup();

    expect(await screen.findByText(/invited to join Acme as administrator/)).toBeInTheDocument();
    expect(lookedUp).toEqual({ token: "secret" });
    expect(window.location.hash).toBe("");
    await user.click(screen.getByRole("button", { name: "Accept the invitation" }));

    expect(await screen.findByText("Your role: administrator")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(`/o/${ORGANIZATION}/settings`);
    expect(accepted).toEqual({ token: "secret" });
  });

  it("asks a visitor with no session to sign in, without an accept button", async () => {
    server.use(
      signedOut(),
      http.post("*/api/invitations/lookup", () => HttpResponse.json(offer)),
    );
    open("secret");

    expect(await screen.findByText(/Sign in/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept the invitation" })).not.toBeInTheDocument();
  });

  it("says when the address is not the invited one", async () => {
    server.use(
      signedIn(),
      http.post("*/api/invitations/lookup", () => HttpResponse.json(offer)),
      http.post("*/api/invitations/accept", () => problem(403, { code: "forbidden" })),
    );
    open("secret");
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Accept the invitation" }));

    expect(await screen.findByText(/This invitation is for ada@example.com/)).toBeInTheDocument();
  });

  it("says when the link cannot be used, and when there is none", async () => {
    server.use(
      signedIn(),
      http.post("*/api/invitations/lookup", () => problem(400, { code: "invalid_link" })),
    );
    open("old");
    expect(await screen.findByText(/cannot be used/)).toBeInTheDocument();
  });

  it("says when the page has no link", async () => {
    server.use(signedIn());
    renderPage(LINK);

    expect(await screen.findByText(/needs the link of an invitation/)).toBeInTheDocument();
  });
});

describe("leaving and deleting from the general page", () => {
  const team = (role: string) =>
    http.get(`*/api/orgs/${ORGANIZATION}`, () =>
      HttpResponse.json({ id: ORGANIZATION, name: "Acme", is_personal: false, role, version: 1 }),
    );

  it("leaves with one click and goes to the start page", async () => {
    server.use(
      signedIn(),
      team("member"),
      http.post(`*/api/orgs/${ORGANIZATION}/leave`, () => new HttpResponse(null, { status: 204 })),
    );
    const router = renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Leave this organization" }));

    expect(await screen.findByTestId("start-page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/");
  });

  it("asks the last member for the name and the password, then deletes by leaving", async () => {
    let sent: unknown;
    let proof = false;
    server.use(
      signedIn(),
      team("owner"),
      http.post("*/api/auth/reauthenticate", () => {
        proof = true;
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(`*/api/orgs/${ORGANIZATION}/leave`, async ({ request }) => {
        const body = (await request.json().catch(() => null)) as { name?: string } | null;
        if (body === null) {
          return problem(403, { code: "reauthentication_required" });
        }
        // The proof comes first: a named leave before it is refused.
        if (!proof) {
          return problem(403, { code: "reauthentication_required" });
        }
        sent = body;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Leave this organization" }));
    expect(await screen.findByText(/You are the last member/)).toBeInTheDocument();
    await user.type(document.getElementById("leave-name") as HTMLElement, "Acme");
    await user.type(
      await screen.findByLabelText("Password", { selector: "#leave-password" }),
      "phrase",
    );
    await user.click(screen.getByRole("button", { name: "Delete the organization and leave" }));

    expect(await screen.findByTestId("start-page")).toBeInTheDocument();
    expect(proof).toBe(true);
    expect(sent).toEqual({ name: "Acme" });
  });

  it("asks for the name when the proof is recent and the API wants the name", async () => {
    server.use(
      signedIn(),
      team("owner"),
      http.post(`*/api/orgs/${ORGANIZATION}/leave`, () =>
        problem(422, { code: "validation_failed" }),
      ),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Leave this organization" }));

    expect(await screen.findByText(/You are the last member/)).toBeInTheDocument();
    expect(screen.queryByText(/not the name of the organization/)).not.toBeInTheDocument();
  });

  it("tells the last owner to name another owner first", async () => {
    server.use(
      signedIn(),
      team("owner"),
      http.post(`*/api/orgs/${ORGANIZATION}/leave`, () => problem(409, { code: "conflict" })),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Leave this organization" }));

    expect(await screen.findByText(/last owner/)).toBeInTheDocument();
  });

  it("offers the deletion to an owner only", async () => {
    server.use(signedIn(), team("admin"));
    renderPage(`/o/${ORGANIZATION}/settings`);

    await screen.findByRole("button", { name: "Leave this organization" });
    expect(
      screen.queryByRole("heading", { name: "Delete the organization" }),
    ).not.toBeInTheDocument();
  });

  it("deletes after the password and the name, and says a wrong name or password", async () => {
    let typed = "wrong";
    const sent: unknown[] = [];
    server.use(
      signedIn(),
      team("owner"),
      http.post("*/api/auth/reauthenticate", async ({ request }) => {
        const body = (await request.json()) as { password: string };
        return new HttpResponse(null, { status: body.password === "phrase" ? 204 : 403 });
      }),
      http.post(`*/api/orgs/${ORGANIZATION}/delete`, async ({ request }) => {
        const body = (await request.json()) as { name: string };
        sent.push(body);
        return body.name === "Acme"
          ? new HttpResponse(null, { status: 204 })
          : problem(422, { code: "validation_failed" });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();
    const name = await screen.findByLabelText("Type the name of the organization to confirm");
    const submit = screen.getByRole("button", { name: "Delete the organization" });

    await user.type(name, "Acme");
    await user.type(await screen.findByLabelText("Password"), typed);
    await user.click(submit);
    expect(await screen.findByText("The password is not right.")).toBeInTheDocument();
    expect(sent).toEqual([]);

    typed = "phrase";
    await user.clear(screen.getByLabelText("Password"));
    await user.type(screen.getByLabelText("Password"), typed);
    await user.clear(name);
    await user.type(name, "Other");
    await user.click(submit);
    expect(await screen.findByText(/not the name of the organization/)).toBeInTheDocument();

    await user.clear(name);
    await user.type(name, "Acme");
    await user.click(submit);
    expect(await screen.findByTestId("start-page")).toBeInTheDocument();
  });

  it("lets the last member without a password leave with a code, kept when the name is wrong", async () => {
    const calls: string[] = [];
    server.use(
      signedIn(),
      team("member"),
      signInMethods("provider"),
      http.post("*/api/auth/reauthenticate/code", () => {
        calls.push("ask");
        return new HttpResponse(null, { status: 202 });
      }),
      http.post("*/api/auth/reauthenticate/code/complete", () => {
        calls.push("complete");
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(`*/api/orgs/${ORGANIZATION}/leave`, async ({ request }) => {
        const body = (await request.json().catch(() => null)) as { name?: string } | null;
        if (body === null) {
          return problem(403, { code: "reauthentication_required" });
        }
        calls.push(`leave ${body.name}`);
        return body.name === "Acme"
          ? new HttpResponse(null, { status: 204 })
          : problem(422, { code: "validation_failed" });
      }),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Leave this organization" }));
    await user.type(
      await screen.findByLabelText("Type the name of the organization to confirm"),
      "Acm",
    );
    expect(screen.queryByText(/your password/)).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Send me a code" }));
    await user.type(await screen.findByLabelText("Code from the email"), "12345678");
    await user.click(screen.getByRole("button", { name: "Delete the organization and leave" }));
    expect(await screen.findByText(/not the name of the organization/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Type the name of the organization to confirm"), "e");
    await user.click(screen.getByRole("button", { name: "Delete the organization and leave" }));

    expect(await screen.findByTestId("start-page")).toBeInTheDocument();
    expect(calls).toEqual(["ask", "complete", "leave Acm", "leave Acme"]);
  });

  it("deletes with a code for an owner without a password, and says when it is refused", async () => {
    const submitted: unknown[] = [];
    server.use(
      signedIn(),
      team("owner"),
      signInMethods("provider"),
      http.post("*/api/auth/reauthenticate/code", () => new HttpResponse(null, { status: 202 })),
      http.post("*/api/auth/reauthenticate/code/complete", async ({ request }) => {
        const body = (await request.json()) as { code: string };
        submitted.push(body);
        return body.code === "12345678"
          ? new HttpResponse(null, { status: 204 })
          : problem(403, { code: "incorrect_code" });
      }),
      http.post(`*/api/orgs/${ORGANIZATION}/delete`, () => new HttpResponse(null, { status: 204 })),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();

    await user.type(
      await screen.findByLabelText("Type the name of the organization to confirm"),
      "Acme",
    );
    await user.click(await screen.findByRole("button", { name: "Send me a code" }));
    const code = await screen.findByLabelText("Code from the email");
    await user.type(code, "87654321");
    await user.click(screen.getByRole("button", { name: "Delete the organization" }));
    expect(await screen.findByText(/This code is wrong or has expired/)).toBeInTheDocument();

    await user.clear(code);
    await user.type(code, "12345678");
    await user.click(screen.getByRole("button", { name: "Delete the organization" }));

    expect(await screen.findByTestId("start-page")).toBeInTheDocument();
    expect(submitted).toEqual([{ code: "87654321" }, { code: "12345678" }]);
  });

  it.each([
    ["leaving", "leave", "Delete the organization and leave"],
    ["deleting", "delete", "Delete the organization"],
  ])("offers a new code when the proof is too old for %s", async (_action, route, submit) => {
    server.use(
      signedIn(),
      team("owner"),
      signInMethods("provider"),
      http.post("*/api/auth/reauthenticate/code", () => new HttpResponse(null, { status: 202 })),
      http.post(
        "*/api/auth/reauthenticate/code/complete",
        () => new HttpResponse(null, { status: 204 }),
      ),
      http.post(`*/api/orgs/${ORGANIZATION}/${route}`, () =>
        problem(403, { code: "reauthentication_required" }),
      ),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);
    const user = userEvent.setup();
    if (route === "leave") {
      await user.click(await screen.findByRole("button", { name: "Leave this organization" }));
    }
    const button = await screen.findByRole("button", { name: submit });
    const form = within(button.closest("form") as HTMLElement);

    await user.type(form.getByLabelText("Type the name of the organization to confirm"), "Acme");
    await user.click(await form.findByRole("button", { name: "Send me a code" }));
    await user.type(await form.findByLabelText("Code from the email"), "12345678");
    await user.click(button);

    expect(await form.findByText(/This code is wrong or has expired/)).toBeInTheDocument();
    expect(form.getByRole("button", { name: "Send me a new code" })).toBeEnabled();
  });

  it("offers neither action on the personal organization", async () => {
    server.use(
      signedIn(),
      http.get(`*/api/orgs/${ORGANIZATION}`, () =>
        HttpResponse.json({
          id: ORGANIZATION,
          name: null,
          is_personal: true,
          role: "owner",
          version: 1,
        }),
      ),
    );
    renderPage(`/o/${ORGANIZATION}/settings`);

    await screen.findByText(/personal organization/);
    expect(
      screen.queryByRole("button", { name: "Leave this organization" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Delete the organization" }),
    ).not.toBeInTheDocument();
  });
});
