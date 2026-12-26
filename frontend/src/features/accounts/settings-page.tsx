import { queryOptions, useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { AccountPageFrame } from "@/components/account-page-frame";
import { Button } from "@/components/ui/button";
import {
  type AccountSettingsResponse,
  accountSettingsGet,
  accountSettingsUpdate,
  configGet,
} from "@/lib/api";
import { showLanguage } from "@/lib/i18n";
import { m } from "@/lib/paraglide/messages";
import { isLocale } from "@/lib/paraglide/runtime";
import { changedSettings, type SettingsChoices, withSaved } from "./settings-changes";

type Theme = SettingsChoices["theme"];
const THEMES: readonly Theme[] = ["system", "light", "dark"];

function themeName(theme: Theme): string {
  switch (theme) {
    case "system":
      return m.settings_theme_system();
    case "light":
      return m.settings_theme_light();
    case "dark":
      return m.settings_theme_dark();
  }
}

function languageName(language: string): string {
  return new Intl.DisplayNames(language, { type: "language" }).of(language) ?? language;
}

type SettingsRead = { settings: AccountSettingsResponse; languages: readonly string[] };

async function readSettings(): Promise<SettingsRead> {
  const [settings, config] = await Promise.all([accountSettingsGet(), configGet()]);
  if (settings.data === undefined || config.data === undefined) {
    throw new Error("unexpected answer");
  }
  // A language is offered when the API accepts it and this build has its messages (ADR-0098).
  return { settings: settings.data, languages: config.data.enabled_languages.filter(isLocale) };
}

// Kept per account, read each time the page opens and forgotten once it is left: the form keeps the
// settings it started from, so it must not start from an old reading.
const settingsOptions = (accountId: string) =>
  queryOptions({
    queryKey: ["account-settings", accountId],
    queryFn: readSettings,
    refetchOnMount: "always",
    gcTime: 0,
  });

// What saving came to; a refusal is a value, a failure is thrown (ADR-0091).
type Saved =
  | { kind: "saved"; settings: AccountSettingsResponse }
  | { kind: "invalid" }
  | { kind: "changed_elsewhere" };

async function saveSettings(
  displayed: AccountSettingsResponse,
  chosen: SettingsChoices,
): Promise<Saved> {
  const changes = changedSettings(displayed, chosen);
  // The API gives a new version to an empty change too, which would refuse a form open elsewhere.
  if (Object.keys(changes).length === 0) {
    return { kind: "saved", settings: displayed };
  }
  const { data, response } = await accountSettingsUpdate({
    body: changes,
    headers: { "If-Match": `"${displayed.version}"` },
  });
  if (data !== undefined) {
    return { kind: "saved", settings: data };
  }
  switch (response?.status) {
    case 422:
      return { kind: "invalid" };
    case 412:
      return { kind: "changed_elsewhere" };
    default:
      throw new Error("unexpected answer");
  }
}

function SelectField({
  id,
  label,
  value,
  onChange,
  children,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <div className="mt-4 flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <select
        id={id}
        className="h-9 rounded-md border border-neutral-300 px-3"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        {children}
      </select>
    </div>
  );
}

function SettingsForm({
  initial,
  languages,
  onReload,
}: {
  initial: AccountSettingsResponse;
  languages: readonly string[];
  onReload: () => Promise<void>;
}) {
  // The settings the choices started from. Their version goes back in `If-Match`, not the one the
  // cache holds now, or a change made elsewhere would be overwritten unseen (ADR-0067).
  const [displayed, setDisplayed] = useState(initial);
  const [chosen, setChosen] = useState<SettingsChoices>(initial);
  const change = useMutation({ mutationFn: () => saveSettings(displayed, chosen) });

  function showSaved(settings: AccountSettingsResponse) {
    setDisplayed(settings);
    const { language } = settings;
    // A language saved on another device is shown here too, once the person saves this form.
    if (language !== displayed.language || (language !== null && languages.includes(language))) {
      showLanguage(language);
    }
  }

  function choose(choice: Partial<SettingsChoices>) {
    // What the last save came to says nothing about the new choice.
    change.reset();
    setChosen({ ...chosen, ...choice });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    // Given to `mutate`, so nothing happens once the page is left or shows another account.
    change.mutate(undefined, {
      onSuccess: (result) => {
        if (result.kind === "saved") {
          showSaved(result.settings);
        }
      },
    });
  }

  const browserTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  // Browsers may leave UTC out of their list.
  const timeZones = withSaved(["UTC", ...Intl.supportedValuesOf("timeZone")], displayed.time_zone);
  return (
    <form onSubmit={submit} noValidate>
      {/* Held while a save is under way, so its answer never meets a choice it did not carry. */}
      <fieldset disabled={change.isPending}>
        <SelectField
          id="theme"
          label={m.settings_theme_label()}
          value={chosen.theme}
          onChange={(value) =>
            choose({ theme: THEMES.find((theme) => theme === value) ?? chosen.theme })
          }
        >
          {THEMES.map((theme) => (
            <option key={theme} value={theme}>
              {themeName(theme)}
            </option>
          ))}
        </SelectField>
        {/* With one language there is nothing to choose (ADR-0076). */}
        {languages.length > 1 && (
          <SelectField
            id="language"
            label={m.settings_language_label()}
            value={chosen.language ?? ""}
            onChange={(value) => choose({ language: value === "" ? null : value })}
          >
            <option value="">{m.settings_language_browser()}</option>
            {withSaved(languages, displayed.language).map((language) => (
              <option key={language} value={language} lang={language}>
                {languageName(language)}
              </option>
            ))}
          </SelectField>
        )}
        <SelectField
          id="time-zone"
          label={m.settings_time_zone_label()}
          value={chosen.time_zone ?? ""}
          onChange={(value) => choose({ time_zone: value === "" ? null : value })}
        >
          <option value="">{m.settings_time_zone_browser({ zone: browserTimeZone })}</option>
          {timeZones.map((zone) => (
            <option key={zone} value={zone}>
              {zone}
            </option>
          ))}
        </SelectField>
        <p className="mt-2 text-sm">{m.settings_not_applied()}</p>
        <div className="mt-4 flex items-center gap-2">
          <input
            id="product-emails"
            type="checkbox"
            checked={chosen.product_emails}
            onChange={(event) => choose({ product_emails: event.target.checked })}
          />
          <label htmlFor="product-emails">{m.settings_product_emails_label()}</label>
        </div>
        <p className="mt-2 text-sm">{m.settings_product_emails_note()}</p>
        <Button type="submit" className="mt-4">
          {m.settings_submit()}
        </Button>
      </fieldset>
      {change.data?.kind === "saved" && (
        <p role="status" className="mt-2">
          {m.settings_saved()}
        </p>
      )}
      {change.data?.kind === "invalid" && (
        <p role="alert" className="mt-2">
          {m.settings_invalid()}
        </p>
      )}
      {change.data?.kind === "changed_elsewhere" && (
        <p role="alert" className="mt-2">
          {m.settings_changed_elsewhere()}{" "}
          <Button type="button" variant="outline" size="sm" onClick={() => void onReload()}>
            {m.settings_reload()}
          </Button>
        </p>
      )}
      {change.isError && (
        <p role="alert" className="mt-2">
          {m.accounts_failed()}
        </p>
      )}
    </form>
  );
}

function AccountSettings({ accountId }: { accountId: string }) {
  const reading = useQuery(settingsOptions(accountId));
  const [reloads, setReloads] = useState(0);
  if (reading.isPending || !reading.isFetchedAfterMount) {
    return <p className="mt-4">{m.accounts_loading()}</p>;
  }
  // Only when nothing was read: a later reading that fails leaves the form and its choices.
  if (reading.isLoadingError) {
    return (
      <p role="alert" className="mt-4">
        {m.accounts_failed()}
      </p>
    );
  }
  return (
    // Keyed by the number of reloads, so the form starts again from what was just read.
    <SettingsForm
      key={reloads}
      initial={reading.data.settings}
      languages={reading.data.languages}
      onReload={async () => {
        const { isSuccess } = await reading.refetch();
        if (isSuccess) {
          setReloads((count) => count + 1);
        }
      }}
    />
  );
}

export function SettingsPage() {
  return (
    <AccountPageFrame title={m.settings_title()}>
      {(account) => <AccountSettings key={account.id} accountId={account.id} />}
    </AccountPageFrame>
  );
}
