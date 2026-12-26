import {
  baseLocale,
  extractLocaleFromNavigator,
  getLocale,
  isLocale,
  overwriteGetLocale,
  setLocale,
} from "@/lib/paraglide/runtime";

const LOCALE_COOKIE = "PARAGLIDE_LOCALE";
const PSEUDO_LOCALE = "en-XA";

// Declares the page's language, and, in development, shows the pseudo-locale until a language is
// chosen (`document.cookie = "PARAGLIDE_LOCALE=en; path=/"` chooses English): a text in plain
// English on screen is then a text written in the code (ADR-0076). Call it before rendering.
export function startLanguage(): void {
  if (import.meta.env.DEV && !document.cookie.includes(`${LOCALE_COOKIE}=`)) {
    overwriteGetLocale(() => PSEUDO_LOCALE);
  }
  document.documentElement.lang = getLocale();
}

// The language the API is told for the emails it sends: the page's own, unless it is the
// pseudo-locale, which no backend offers (the API then uses its first language).
export function emailLanguage(): string | undefined {
  const language = getLocale();
  return language === PSEUDO_LOCALE ? undefined : language;
}

// Shows the interface in the language an account saved, or, for `null`, in the browser's language
// when the application has it, else in English (C04). The page reloads when the language changes
// (ADR-0076), so save what it holds before calling this.
export function showLanguage(saved: string | null): void {
  const language = saved ?? extractLocaleFromNavigator() ?? baseLocale;
  if (isLocale(language)) {
    void setLocale(language);
  }
}
