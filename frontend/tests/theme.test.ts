// The web application's styles take their colors from the shared theme, `packages/theme` (ADR-0104,
// ADR-0106). Tailwind drops a class whose token is not declared without a word, so the styles are
// compiled here, by the plugin the build uses.
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import tailwindcss from "@tailwindcss/vite";
import { build } from "vite";
import { beforeAll, describe, expect, it } from "vitest";

// Tailwind reads the class names of every file under the root it is given: the application's sources
// only, or the names written in this file would count as used.
const sources = resolve(import.meta.dirname, "../src");
const themeFile = resolve(import.meta.dirname, "../../packages/theme/theme.css");
const BUILD_TIMEOUT_MS = 60_000;

async function compileStyles(): Promise<string> {
  const result = await build({
    configFile: false,
    root: sources,
    logLevel: "silent",
    plugins: [tailwindcss()],
    build: {
      write: false,
      cssMinify: false,
      rolldownOptions: { input: resolve(sources, "index.css") },
    },
  });
  const styles = (Array.isArray(result) ? result : [result])
    .flatMap((built) => ("output" in built ? built.output : []))
    .find((file) => file.fileName.endsWith(".css"));
  if (styles?.type !== "asset") {
    throw new Error("The build wrote no style sheet.");
  }
  return styles.source.toString();
}

/** The value of a custom property, with a property it refers to replaced by that one's value. */
function tokenValue(styles: string, property: string): string | undefined {
  const value = new RegExp(`${property}:\\s*([^;]+);`).exec(styles)?.[1];
  const reference = value === undefined ? undefined : /^var\((--[\w-]+)\)$/.exec(value)?.[1];
  return reference === undefined ? value : tokenValue(styles, reference);
}

/** The colors of Tailwind's palette the rules use, whatever the class; the tokens' own values are left out. */
function paletteColorsIn(styles: string): readonly string[] {
  const rules = styles.replace(/^\s*--color-[\w-]+:[^;]+;/gm, "");
  return rules.match(/var\(--color-(?:white|black|[a-z]+-\d{2,3})\b/g) ?? [];
}

describe("the shared theme", () => {
  let styles = "";
  beforeAll(async () => {
    styles = await compileStyles();
  }, BUILD_TIMEOUT_MS);

  it.each([
    ["bg-background", "--color-background", "#fff"],
    ["bg-primary", "--color-primary", "oklch(20.5% 0 none)"],
    ["hover\\:bg-primary-hover", "--color-primary-hover", "oklch(26.9% 0 none)"],
    ["text-primary-foreground", "--color-primary-foreground", "#fff"],
    ["hover\\:bg-accent", "--color-accent", "oklch(97% 0 none)"],
    ["border-input", "--color-input", "oklch(87% 0 none)"],
  ])("MOB-R3: %s keeps the color the pages have", async (className, token, color) => {
    expect(styles).toContain(`.${className}`);
    expect(styles).toContain(`var(${token})`);
    expect(tokenValue(styles, token)).toBe(color);
    expect(await readFile(themeFile, "utf-8")).toContain(`${token}:`);
  });

  it("MOB-R3: no page uses a color of Tailwind's palette directly", () => {
    expect(paletteColorsIn(styles)).toEqual([]);
  });

  it.each([
    [".border-t-neutral-300 { border-top-color: var(--color-neutral-300); }", 1],
    [".ring-offset-white { --tw-ring-offset-color: var(--color-white); }", 1],
    [".border-spacing-100 { --tw-border-spacing-x: calc(var(--spacing) * 100); }", 0],
    [":root {\n  --color-input: var(--color-neutral-300);\n}", 0],
  ])("MOB-R3: %s names %i colors of the palette", (rule, count) => {
    expect(paletteColorsIn(rule)).toHaveLength(count);
  });

  it("MOB-R3: the application's own style sheet declares no color", async () => {
    expect(await readFile(resolve(sources, "index.css"), "utf-8")).not.toContain("--color-");
  });
});
