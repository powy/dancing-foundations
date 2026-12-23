import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SiteFooter } from "@/components/site-footer";
import { overwriteGetLocale } from "@/lib/paraglide/runtime";
import { CONSENT_LIFETIME_MS, mayUseOptionalCookies, readChoice, saveChoice } from "./consent";
import { ConsentBanner } from "./consent-banner";
import { CookiesPage } from "./cookies-page";
import { NoticePage } from "./notice-page";
import { PrivacyPage } from "./privacy-page";
import { placeholders, publisher } from "./publisher";
import { TermsPage } from "./terms-page";

// The pages in a root like the application's (outlet, footer, consent banner), with a plain
// page to stand for any other.
function renderAt(path: string) {
  const rootRoute = createRootRoute({
    component: () => (
      <>
        <Outlet />
        <SiteFooter />
        <ConsentBanner />
      </>
    ),
  });
  const page = (path: string, component: () => ReactNode) =>
    createRoute({ getParentRoute: () => rootRoute, path, component });
  const routeTree = rootRoute.addChildren([
    page("/", () => null),
    page("/legal/notice", NoticePage),
    page("/legal/privacy", PrivacyPage),
    page("/legal/cookies", CookiesPage),
    page("/legal/terms", TermsPage),
  ]);
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  render(<RouterProvider router={router} />);
}

beforeEach(() => {
  window.localStorage.clear();
});
afterEach(() => {
  overwriteGetLocale(() => "en");
});

describe("the legal pages", () => {
  it.each([
    ["/legal/notice", "Legal notice"],
    ["/legal/privacy", "Privacy policy"],
    ["/legal/cookies", "Cookie policy"],
    ["/legal/terms", "Terms of use"],
  ])("%s opens without a session and shows its title", async (path, title) => {
    renderAt(path);

    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("have a lawyer review it");
  });

  it("links to the four pages from the footer of any page", async () => {
    renderAt("/");

    const footer = await screen.findByRole("navigation", { name: "Legal information" });
    const hrefs = Array.from(footer.querySelectorAll("a")).map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(["/legal/notice", "/legal/privacy", "/legal/cookies", "/legal/terms"]);
  });

  it("shows the placeholders of the publisher, never a made-up entity", async () => {
    renderAt("/legal/notice");

    // The foundation ships only placeholders: a project that fills `publisher.ts` replaces this check.
    expect(await screen.findByText(/TO FILL: publisher name/)).toBeInTheDocument();
    expect(placeholders(publisher)).toHaveLength(Object.keys(publisher).length);
  });

  it("states that the terms' Article 14 sections are required", async () => {
    renderAt("/legal/terms");

    expect((await screen.findAllByText(/Article 14 of the Digital Services Act/)).length).toBe(4);
  });

  it("lists the strictly necessary cookies and no consent banner", async () => {
    renderAt("/legal/cookies");

    expect(await screen.findByText("__Host-session")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });

  it("shows the French draft, footer included", async () => {
    overwriteGetLocale(() => "fr");
    renderAt("/legal/notice");

    expect(
      await screen.findByRole("heading", { level: 1, name: "Mentions légales" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Politique de confidentialité" })).toBeInTheDocument();
  });

  it("shows no plain English in the pseudo-locale on a page and its footer", async () => {
    overwriteGetLocale(() => "en-XA");
    renderAt("/legal/privacy");

    const heading = await screen.findByRole("heading", { level: 1 });
    expect(heading.textContent).toMatch(/^\[.*·\]$/);
    const footer = screen.getByRole("navigation");
    expect(footer.textContent).not.toMatch(/Legal|Privacy|Cookie|Terms/);
  });
});

describe("consent", () => {
  it("is disabled by default: nothing is shown and nothing is stored or set", async () => {
    renderAt("/legal/cookies");
    await screen.findByRole("heading", { level: 1 });

    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    expect(window.localStorage.length).toBe(0);
    // The only cookie is the language one, which the cookie policy lists as strictly necessary.
    const others = document.cookie
      .split("; ")
      .filter((cookie) => cookie !== "" && !cookie.startsWith("PARAGLIDE_LOCALE="));
    expect(others).toEqual([]);
  });

  it("when enabled, asks first and keeps optional cookies closed until accepted", async () => {
    render(<ConsentBanner enabled />);

    expect(mayUseOptionalCookies(window.localStorage, Date.now(), true)).toBe(false);
    expect(window.localStorage.length).toBe(0);
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));

    expect(mayUseOptionalCookies(window.localStorage, Date.now(), true)).toBe(true);
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });

  it("closes on a choice even when the browser blocks storage, and keeps the gate closed", async () => {
    const blocked = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    try {
      render(<ConsentBanner enabled />);

      await userEvent.click(screen.getByRole("button", { name: "Accept" }));

      expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
      expect(mayUseOptionalCookies(window.localStorage, Date.now(), true)).toBe(false);
    } finally {
      blocked.mockRestore();
    }
  });

  it("does not ask again while a remembered choice is valid", () => {
    saveChoice(window.localStorage, "refused", Date.now());
    render(<ConsentBanner enabled />);

    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });

  it("refusing is as easy as accepting and keeps the gate closed", async () => {
    render(<ConsentBanner enabled />);

    await userEvent.click(screen.getByRole("button", { name: "Refuse" }));

    expect(readChoice(window.localStorage, Date.now())).toBe("refused");
    expect(mayUseOptionalCookies(window.localStorage, Date.now(), true)).toBe(false);
  });

  it("asks again once the remembered choice is old", () => {
    saveChoice(window.localStorage, "accepted", 1000);

    expect(readChoice(window.localStorage, 1000 + CONSENT_LIFETIME_MS - 1)).toBe("accepted");
    expect(readChoice(window.localStorage, 1000 + CONSENT_LIFETIME_MS)).toBeNull();
  });

  it("does not trust a choice dated in the future", () => {
    saveChoice(window.localStorage, "accepted", 5000);

    expect(readChoice(window.localStorage, 4000)).toBeNull();
  });

  it("treats an unreadable stored choice as no choice", () => {
    window.localStorage.setItem("consent", "{not json");

    expect(readChoice(window.localStorage, Date.now())).toBeNull();
  });

  it("never opens the gate while the switch is off, even after an acceptance", () => {
    saveChoice(window.localStorage, "accepted", Date.now());

    expect(mayUseOptionalCookies(window.localStorage, Date.now())).toBe(false);
  });
});
