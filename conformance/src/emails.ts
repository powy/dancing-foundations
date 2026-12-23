// The texts of the emails, read from the shared catalogs of `contract/emails/` (CTR-R23): a case
// compares what the mail catcher received with what the contract says, never with a copy.
import { readFileSync } from "node:fs";

/** The name the application gives itself in an email when `APP_APPLICATION_NAME` is not set. */
export const APPLICATION_NAME = "Application";

function unquote(text: string): string {
  return JSON.parse(text) as string;
}

/** The translations of one language, by English source text; the catalogs hold one-line entries. */
function readCatalog(language: string): Map<string, string> {
  const path = new URL(
    `../../contract/emails/${language}/LC_MESSAGES/messages.po`,
    import.meta.url,
  );
  const catalog = new Map<string, string>();
  let source: string | undefined;
  for (const line of readFileSync(path, "utf-8").split("\n")) {
    if (line.startsWith("msgid ")) source = unquote(line.slice(6));
    else if (line.startsWith("msgstr ") && source !== undefined) {
      if (source !== "") catalog.set(source, unquote(line.slice(7)));
      source = undefined;
    }
  }
  return catalog;
}

/** The subject the contract gives an email in `language`, given its English source text. */
export function subjectIn(language: string, source: string): string {
  const text = readCatalog(language).get(source);
  if (text === undefined) throw new Error(`no ${language} text for ${source}`);
  return text.replace("%(application)s", APPLICATION_NAME);
}
