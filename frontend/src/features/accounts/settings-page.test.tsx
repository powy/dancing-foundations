import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type AccountSettingsResponse, client } from "@/lib/api";
import { overwriteGetLocale, overwriteSetLocale } from "@/lib/paraglide/runtime";
import { createQueryClient } from "@/query-client";
import { createAppRouter } from "@/router";
import { server } from "../../../tests/server";

const DEFAULTS: AccountSettingsResponse = {
  theme: "system",
  language: null,
  time_zone: null,
  product_emails: false,
  version: 1,
};

// The languages the page asked the application to switch to; the real switch reloads the page.
let switchedTo: string[];

beforeEach(() => {
  client.setConfig({ baseUrl: "http://localhost" });
  overwriteGetLocale(() => "en");
  switchedTo = [];
  overwriteSetLocale((language) => {
    switchedTo.push(language);
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

const problem = (status: number, code: string) =>
  HttpResponse.json({ status, code, errors: [], params: {}, request_id: null }, { status });

const signedIn = () =>
  http.get("*/api/account", () =>
    HttpResponse.json({
      id: "0190d3a0-0000-7000-8000-000000000001",
      email: "ada@example.com",
      email_verified: true,
      display_name: null,
      default_organization_id: "0190d3a0-0000-7000-8000-0000000000cc",
    }),
  );
const offers = (...languages: string[]) =>
  http.get("*/api/config", () => HttpResponse.json({ flags: {}, enabled_languages: languages }));

// An API that holds the settings: it refuses a change made from another version, as the real one
// does, and records each change with the version it was made from.
function holdsSettings(initial: Partial<AccountSettingsResponse> = {}) {
  let stored = { ...DEFAULTS, ...initial };
  const changes: { ifMatch: string | null; body: unknown }[] = [];
  server.use(
    http.get("*/api/account/settings", () => HttpResponse.json(stored)),
    http.patch("*/api/account/settings", async ({ request }) => {
      const body = (await request.json()) as Partial<AccountSettingsResponse>;
      const ifMatch = request.headers.get("If-Match");
      changes.push({ ifMatch, body });
      if (ifMatch !== `"${stored.version}"`) {
        return problem(412, "precondition_failed");
      }
      stored = { ...stored, ...body, version: stored.version + 1 };
      return HttpResponse.json(stored);
    }),
  );
  return {
    changes,
    changeElsewhere: (change: Partial<AccountSettingsResponse>) => {
      stored = { ...stored, ...change, version: stored.version + 1 };
    },
  };
}

function openSettings(queryClient = createQueryClient()) {
  const history = createMemoryHistory({ initialEntries: ["/account/settings"] });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={createAppRouter(queryClient, history)} />
    </QueryClientProvider>,
  );
  return queryClient;
}

const save = () => userEvent.click(screen.getByRole("button", { name: "Save" }));

describe("the account settings page", () => {
  it("shows the defaults of an account that never chose anything", async () => {
    server.use(signedIn(), offers("en"));
    holdsSettings();
    openSettings();

    expect(await screen.findByLabelText("Theme")).toHaveDisplayValue("Same as my device");
    expect(screen.getByLabelText("Time zone")).toHaveDisplayValue(
      `Same as my browser (${Intl.DateTimeFormat().resolvedOptions().timeZone})`,
    );
    expect(screen.getByLabelText("Send me emails about the product")).not.toBeChecked();
    expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "The theme and the time zone are saved with your account, but the pages do not use them yet.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Emails about the security of your account are always sent."),
    ).toBeInTheDocument();
  });

  it("shows the settings that were saved", async () => {
    server.use(signedIn(), offers("en", "fr"));
    holdsSettings({
      theme: "dark",
      language: "fr",
      time_zone: "Europe/Paris",
      product_emails: true,
    });
    openSettings();

    expect(await screen.findByLabelText("Theme")).toHaveDisplayValue("Dark");
    expect(screen.getByLabelText("Language")).toHaveDisplayValue("français");
    expect(screen.getByLabelText("Time zone")).toHaveDisplayValue("Europe/Paris");
    expect(screen.getByLabelText("Send me emails about the product")).toBeChecked();
  });

  it("shows a saved time zone the browser does not list", async () => {
    server.use(signedIn(), offers("en"));
    holdsSettings({ time_zone: "Etc/GMT+5" });
    openSettings();

    expect(await screen.findByLabelText("Time zone")).toHaveDisplayValue("Etc/GMT+5");
  });

  it("saves only what was changed, each time from the version it shows", async () => {
    server.use(signedIn(), offers("en"));
    const { changes } = holdsSettings({ time_zone: "Europe/Paris", version: 4 });
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Theme"), "Dark");
    await userEvent.click(screen.getByLabelText("Send me emails about the product"));
    await save();
    expect(await screen.findByRole("status")).toHaveTextContent("Your settings are saved.");

    await userEvent.selectOptions(screen.getByLabelText("Time zone"), "UTC");
    await save();
    await waitFor(() => expect(changes).toHaveLength(2));

    expect(changes).toEqual([
      { ifMatch: '"4"', body: { theme: "dark", product_emails: true } },
      { ifMatch: '"5"', body: { time_zone: "UTC" } },
    ]);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("goes back to the browser's time zone with a null", async () => {
    server.use(signedIn(), offers("en"));
    const { changes } = holdsSettings({ time_zone: "Europe/Paris" });
    openSettings();

    await userEvent.selectOptions(
      await screen.findByLabelText("Time zone"),
      screen.getByRole("option", { name: /^Same as my browser/ }),
    );
    await save();

    await screen.findByRole("status");
    expect(changes).toEqual([{ ifMatch: '"1"', body: { time_zone: null } }]);
  });

  it("shows what was saved when the page is opened again", async () => {
    server.use(signedIn(), offers("en"));
    const { changes } = holdsSettings();
    const queryClient = openSettings();
    await userEvent.selectOptions(await screen.findByLabelText("Theme"), "Dark");
    await save();
    await screen.findByRole("status");

    cleanup();
    openSettings(queryClient);
    expect(await screen.findByLabelText("Theme")).toHaveDisplayValue("Dark");
    await userEvent.selectOptions(screen.getByLabelText("Theme"), "Light");
    await save();
    await screen.findByRole("status");
    expect(changes[1]).toEqual({ ifMatch: '"2"', body: { theme: "light" } });
  });

  it("does not call a change saved once another one is made", async () => {
    server.use(signedIn(), offers("en"));
    holdsSettings();
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Theme"), "Dark");
    await save();
    expect(await screen.findByRole("status")).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Theme"), "Light");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("never overwrites a change made elsewhere, and shows it once reloaded", async () => {
    server.use(signedIn(), offers("en"));
    const settings = holdsSettings();
    const queryClient = openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Theme"), "Dark");
    settings.changeElsewhere({ time_zone: "Asia/Tokyo" });
    // As when the window gets the focus back: what is read again does not move the form's version.
    await queryClient.refetchQueries();
    await save();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Your settings were changed somewhere else.");
    expect(settings.changes).toEqual([{ ifMatch: '"1"', body: { theme: "dark" } }]);

    await userEvent.click(within(alert).getByRole("button", { name: "Reload" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Time zone")).toHaveDisplayValue("Asia/Tokyo"),
    );
    expect(screen.getByLabelText("Theme")).toHaveDisplayValue("Same as my device");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says so when a choice is refused", async () => {
    server.use(signedIn(), offers("en"));
    holdsSettings();
    server.use(http.patch("*/api/account/settings", () => problem(422, "validation_failed")));
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Time zone"), "Europe/Paris");
    await save();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "One of these choices is not accepted.",
    );
  });

  it("says so when the settings cannot be saved", async () => {
    server.use(signedIn(), offers("en"));
    holdsSettings();
    server.use(http.patch("*/api/account/settings", () => problem(503, "service_unavailable")));
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Theme"), "Dark");
    await save();

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong. Try again.");
    expect(screen.getByLabelText("Theme")).toHaveDisplayValue("Dark");
  });

  it("says so when the settings cannot be read", async () => {
    server.use(
      signedIn(),
      offers("en"),
      http.get("*/api/account/settings", () => problem(503, "service_unavailable")),
    );
    openSettings();

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong. Try again.");
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("says so when the offered languages cannot be read", async () => {
    server.use(
      signedIn(),
      http.get("*/api/config", () => problem(503, "service_unavailable")),
    );
    holdsSettings();
    openSettings();

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong. Try again.");
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("invites a visitor with no session to sign in", async () => {
    server.use(http.get("*/api/account", () => problem(401, "unauthenticated")));
    openSettings();

    expect(await screen.findByRole("status")).toHaveTextContent("You are not signed in.");
    expect(screen.queryByLabelText("Theme")).toBeNull();
  });
});

describe("the language setting", () => {
  it("is hidden while the application offers one language", async () => {
    server.use(signedIn(), offers("en"));
    holdsSettings();
    openSettings();

    expect(await screen.findByLabelText("Theme")).toBeInTheDocument();
    expect(screen.queryByLabelText("Language")).toBeNull();
  });

  it("offers each language of the application under its own name", async () => {
    server.use(signedIn(), offers("en", "fr"));
    holdsSettings();
    openSettings();

    const options = within(await screen.findByLabelText("Language")).getAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual([
      "Same as my browser",
      "English",
      "français",
    ]);
  });

  it("switches the interface once the language is saved", async () => {
    server.use(signedIn(), offers("en", "fr"));
    const { changes } = holdsSettings();
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Language"), "français");
    expect(switchedTo).toEqual([]);
    await save();

    await waitFor(() => expect(switchedTo).toEqual(["fr"]));
    expect(changes).toEqual([{ ifMatch: '"1"', body: { language: "fr" } }]);
  });

  it("goes back to the browser's language", async () => {
    server.use(signedIn(), offers("en", "fr"));
    const { changes } = holdsSettings({ language: "fr" });
    overwriteGetLocale(() => "fr");
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Langue"), "Comme mon navigateur");
    await userEvent.click(screen.getByRole("button", { name: "Enregistrer" }));

    // The test browser's language is English.
    await waitFor(() => expect(switchedTo).toEqual(["en"]));
    expect(changes).toEqual([{ ifMatch: '"1"', body: { language: null } }]);
  });

  it.each([
    { browser: "fr-FR", saved: "en", expected: "fr" },
    { browser: "de-DE", saved: "fr", expected: "en" },
  ])("follows a $browser browser with $expected", async ({ browser, saved, expected }) => {
    vi.spyOn(window.navigator, "languages", "get").mockReturnValue([browser]);
    server.use(signedIn(), offers("en", "fr"));
    const { changes } = holdsSettings({ language: saved });
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Language"), "Same as my browser");
    await save();

    await waitFor(() => expect(switchedTo).toEqual([expected]));
    expect(changes).toEqual([{ ifMatch: '"1"', body: { language: null } }]);
  });

  it("does not switch when another setting is saved, or when the language is refused", async () => {
    server.use(signedIn(), offers("en", "fr"));
    holdsSettings();
    openSettings();

    await userEvent.selectOptions(await screen.findByLabelText("Theme"), "Dark");
    await save();
    await screen.findByRole("status");

    server.use(http.patch("*/api/account/settings", () => problem(422, "validation_failed")));
    await userEvent.selectOptions(screen.getByLabelText("Language"), "français");
    await save();
    await screen.findByRole("alert");
    expect(switchedTo).toEqual([]);
  });
});
