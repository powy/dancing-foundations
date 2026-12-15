// The translation system (ADR-0076): the messages, in English, in the disabled French draft and in
// the pseudo-locale, and the way the build derives the languages it compiles.
import { ParaglideMessage } from "@inlang/paraglide-js-react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { m } from "@/lib/paraglide/messages";
import { derivedSettings, enabledLocales } from "../tools/messages-project";
import { pseudoLocalize } from "../tools/pseudo";

const english = { locale: "en" } as const;
const french = { locale: "fr" } as const;
const pseudo = { locale: "en-XA" } as const;

describe("the messages", () => {
  it("answers a simple message in each language", () => {
    expect(m.health_title({}, english)).toBe("API health");
    expect(m.health_title({}, french)).toBe("État de l’API");
  });

  it("fills in a required parameter", () => {
    expect(m.health_process({ status: "ok" }, english)).toBe("Process: ok");
    expect(m.health_process({ status: "ok" }, french)).toBe("Processus : ok");
  });

  // In English 0 is a plural; in French it takes the singular (`Intl.PluralRules`).
  it.each([
    [0, "0 checks are failing.", "0 vérification échoue."],
    [1, "1 check is failing.", "1 vérification échoue."],
    [2, "2 checks are failing.", "2 vérifications échouent."],
  ])("picks the plural for %i, in English and in French", (count, en, fr) => {
    expect(m.health_failing({ count }, english)).toBe(en);
    expect(m.health_failing({ count }, french)).toBe(fr);
  });

  it("lets the translator place the link inside the sentence", () => {
    const renderIn = (locale: "en" | "fr") =>
      render(
        <ParaglideMessage
          message={m.health_back}
          options={{ locale }}
          markup={{ link: ({ children }) => <a href="/">{children}</a> }}
        />,
      );

    const { container, unmount } = renderIn("en");
    expect(container).toHaveTextContent("Back to the home page.");
    expect(screen.getByRole("link")).toHaveTextContent("home page");
    unmount();

    const { container: frenchContainer } = renderIn("fr");
    expect(frenchContainer).toHaveTextContent("Retour à la page d’accueil.");
    expect(screen.getByRole("link")).toHaveTextContent("page d’accueil");
  });

  it("answers in the pseudo-locale, with the parameters kept", () => {
    expect(m.health_title({}, pseudo)).toBe("[ÁÞÎ ĥéáļţĥ······]");
    expect(m.health_process({ status: "ok" }, pseudo)).toMatch(/^\[.*ok.*\]$/);
    expect(m.health_failing({ count: 2 }, pseudo)).toBe("[2 çĥéçķš áŕé ƒáîļîñĝ.··········]");
  });
});

describe("the pseudo-locale", () => {
  it("accents the letters, pads the text and keeps the placeholders and markup", () => {
    expect(pseudoLocalize("Settings")).toBe("[Ŝéţţîñĝš·····]");
    expect(pseudoLocalize("Hello {name}!")).toBe("[Ĥéļļö {name}!···]");
    expect(pseudoLocalize("Go {#link}back{/link}")).toBe("[Ĝö {#link}ƀáçķ{/link}····]");
  });
});

describe("the languages a build compiles", () => {
  const committed = { baseLocale: "en", locales: ["en", "fr"] };

  it("reads the enabled languages, English by default", () => {
    expect(enabledLocales(undefined)).toEqual(["en"]);
    expect(enabledLocales("")).toEqual(["en"]);
    expect(enabledLocales("en, fr")).toEqual(["en", "fr"]);
  });

  it("leaves the French draft out of production until it is enabled", () => {
    expect(derivedSettings(committed, { pseudo: false, enabled: ["en"] }).locales).toEqual(["en"]);
    expect(derivedSettings(committed, { pseudo: false, enabled: ["en", "fr"] }).locales).toEqual([
      "en",
      "fr",
    ]);
  });

  it("compiles every language and the pseudo-locale in development and tests", () => {
    expect(derivedSettings(committed, { pseudo: true, enabled: ["en"] }).locales).toEqual([
      "en",
      "fr",
      "en-XA",
    ]);
  });

  it("refuses a language without a catalog, and a list without the base language", () => {
    expect(() => derivedSettings(committed, { pseudo: false, enabled: ["en", "de"] })).toThrow(
      "without a catalog: de",
    );
    expect(() => derivedSettings(committed, { pseudo: false, enabled: ["fr"] })).toThrow(
      "base language en",
    );
  });
});
