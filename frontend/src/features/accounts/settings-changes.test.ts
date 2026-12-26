import { describe, expect, it } from "vitest";
import { changedSettings, type SettingsChoices, withSaved } from "./settings-changes";

const DISPLAYED: SettingsChoices = {
  theme: "system",
  language: "fr",
  time_zone: "Europe/Paris",
  product_emails: true,
};

describe("changedSettings", () => {
  it("names nothing when nothing was chosen", () => {
    expect(changedSettings(DISPLAYED, { ...DISPLAYED })).toEqual({});
  });

  it("names each setting that differs, with null and false as values", () => {
    const chosen: SettingsChoices = {
      theme: "dark",
      language: null,
      time_zone: null,
      product_emails: false,
    };

    expect(changedSettings(DISPLAYED, chosen)).toEqual(chosen);
  });
});

describe("withSaved", () => {
  it("adds the saved choice when it is missing, and offers each choice once", () => {
    expect(withSaved(["UTC", "Asia/Tokyo", "UTC"], "Etc/GMT+5")).toEqual([
      "UTC",
      "Asia/Tokyo",
      "Etc/GMT+5",
    ]);
    expect(withSaved(["en", "fr"], "fr")).toEqual(["en", "fr"]);
    expect(withSaved(["en", "fr"], null)).toEqual(["en", "fr"]);
  });
});
