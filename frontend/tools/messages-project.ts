// The Paraglide project the build compiles (ADR-0076). The committed project lists every
// language that has a catalog; this module derives the one to compile:
//   - production: only the enabled languages (`ENABLED_LOCALES`, English by default), so a
//     disabled draft never reaches a user;
//   - development and tests: every language, and the pseudo-locale generated from English.
// The derived project is written to `.messages/` (never committed) and the output goes to
// `src/lib/paraglide/` (never committed either: the build rebuilds it).
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { type Catalog, pseudoCatalog } from "./pseudo.ts";

export const PSEUDO_LOCALE = "en-XA";
const BASE_LOCALE = "en";
const root = resolve(import.meta.dirname, "..");
const DERIVED_FOLDER = join(root, ".messages");

type Settings = Readonly<{
  baseLocale: string;
  locales: readonly string[];
  [key: string]: unknown;
}>;

export type CompileOptions = Readonly<{
  project: string;
  outdir: string;
  emitTsDeclarations: boolean;
  strategy: ("cookie" | "preferredLanguage" | "baseLocale")[];
}>;

function readJson<T>(path: string): T {
  return JSON.parse(readFileSync(path, "utf-8")) as T;
}

export function enabledLocales(value: string | undefined): readonly string[] {
  const names = (value ?? "")
    .split(",")
    .map((name) => name.trim())
    .filter((name) => name !== "");
  return names.length === 0 ? [BASE_LOCALE] : names;
}

// Pure: the settings of the project to compile, from the committed ones.
export function derivedSettings(
  committed: Settings,
  options: Readonly<{ pseudo: boolean; enabled: readonly string[] }>,
): Settings {
  const locales = options.pseudo
    ? [...committed.locales, PSEUDO_LOCALE]
    : committed.locales.filter((locale) => options.enabled.includes(locale));
  const unknown = options.enabled.filter((locale) => !committed.locales.includes(locale));
  if (unknown.length > 0) {
    throw new Error(`ENABLED_LOCALES names a language without a catalog: ${unknown.join(", ")}.`);
  }
  if (!locales.includes(committed.baseLocale)) {
    throw new Error(`ENABLED_LOCALES must include the base language ${committed.baseLocale}.`);
  }
  return {
    ...committed,
    locales,
    "plugin.inlang.messageFormat": { pathPattern: "./messages/{locale}.json" },
  };
}

export function prepareProject(
  options: Readonly<{ pseudo: boolean; enabled?: string | undefined }>,
): CompileOptions {
  const committed = readJson<Settings>(join(root, "project.inlang", "settings.json"));
  const settings = derivedSettings(committed, {
    pseudo: options.pseudo,
    enabled: enabledLocales(options.enabled),
  });
  // The catalogs are rewritten; the folder stays, since it holds Paraglide's cache of its plugin,
  // which a compile without the network falls back on.
  rmSync(join(DERIVED_FOLDER, "messages"), { recursive: true, force: true });
  mkdirSync(join(DERIVED_FOLDER, "project.inlang"), { recursive: true });
  mkdirSync(join(DERIVED_FOLDER, "messages"), { recursive: true });
  writeFileSync(
    join(DERIVED_FOLDER, "project.inlang", "settings.json"),
    `${JSON.stringify(settings, null, 2)}\n`,
  );
  for (const locale of settings.locales) {
    const catalogPath =
      locale === PSEUDO_LOCALE ? undefined : join(root, "messages", `${locale}.json`);
    const catalog =
      catalogPath === undefined
        ? pseudoCatalog(readJson<Catalog>(join(root, "messages", `${committed.baseLocale}.json`)))
        : readJson<Catalog>(catalogPath);
    writeFileSync(
      join(DERIVED_FOLDER, "messages", `${locale}.json`),
      `${JSON.stringify(catalog, null, 2)}\n`,
    );
  }
  return {
    project: join(DERIVED_FOLDER, "project.inlang"),
    outdir: join(root, "src", "lib", "paraglide"),
    emitTsDeclarations: true,
    // The language of the account comes first once there is one (ADR-0076); until then, the
    // choice made on this device, then the browser's language among the compiled ones.
    strategy: ["cookie", "preferredLanguage", "baseLocale"],
  };
}
