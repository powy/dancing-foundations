import type { AccountSettingsChange, AccountSettingsResponse } from "@/lib/api";

// The settings a person chooses (C04): all but the version, which the API gives.
export type SettingsChoices = Omit<AccountSettingsResponse, "version">;

// Only what differs from the settings the form displayed: the API stores what the person set and
// never a default they left alone (ADR-0016). A `null` clears a setting (ADR-0062).
export function changedSettings(
  displayed: SettingsChoices,
  chosen: SettingsChoices,
): AccountSettingsChange {
  return {
    ...(chosen.theme === displayed.theme ? {} : { theme: chosen.theme }),
    ...(chosen.language === displayed.language ? {} : { language: chosen.language }),
    ...(chosen.time_zone === displayed.time_zone ? {} : { time_zone: chosen.time_zone }),
    ...(chosen.product_emails === displayed.product_emails
      ? {}
      : { product_emails: chosen.product_emails }),
  };
}

// What a list offers: its choices, each once, and the saved one when it is not among them, so the
// form always shows what is saved.
export function withSaved(choices: readonly string[], saved: string | null): readonly string[] {
  return [...new Set([...choices, ...(saved === null ? [] : [saved])])];
}
