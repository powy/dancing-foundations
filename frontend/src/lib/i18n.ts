import { getLocale, overwriteGetLocale } from "@/lib/paraglide/runtime";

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
