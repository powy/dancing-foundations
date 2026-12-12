// The lint, type and boundary rules, each seen failing on one deliberate fault (ADR-0027,
// ADR-0047, ADR-0003). Every case writes a small project in a temporary folder, with this
// project's own configuration, and runs the real tool on it: a rule that stops being
// enforced makes its case fail, and a fault that no tool reports cannot hide behind a
// tool that failed to start, since each case also names what the tool must say.
import { execFile } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { promisify } from "node:util";
import { describe, expect, it } from "vitest";

const execFileAsync = promisify(execFile);
const projectRoot = resolve(import.meta.dirname, "..");
const SLOW_TOOL_TIMEOUT_MS = 60_000;
const TOOL_TIMEOUT_MS = 45_000;

type Tool = "biome" | "tsc" | "depcruise";
type Files = Readonly<Record<string, string>>;
type Outcome = Readonly<{ exitCode: number; output: string }>;

const commandOf = (tool: Tool): readonly [string, readonly string[]] => {
  switch (tool) {
    case "biome":
      return ["biome", ["check", "src"]];
    case "tsc":
      return ["tsc", ["--noEmit"]];
    case "depcruise":
      return ["depcruise", ["--config", ".dependency-cruiser.cjs", "src"]];
  }
};

async function makeProject(files: Files): Promise<string> {
  const folder = await mkdtemp(join(tmpdir(), "frontend-rules-"));
  await symlink(join(projectRoot, "node_modules"), join(folder, "node_modules"));
  for (const name of ["package.json", "tsconfig.json", ".dependency-cruiser.cjs"]) {
    await cp(join(projectRoot, name), join(folder, name));
  }
  // The plugin of the visible texts, and the compiled messages the type check reads (the build
  // compiles them before every tool, so they exist here).
  await cp(join(projectRoot, "biome-plugins"), join(folder, "biome-plugins"), { recursive: true });
  await cp(join(projectRoot, "src/lib/paraglide"), join(folder, "src/lib/paraglide"), {
    recursive: true,
  });
  // The project's rules, without the version-control link: the temporary folder is no repository.
  const biomeConfiguration = JSON.parse(await readFile(join(projectRoot, "biome.json"), "utf-8"));
  biomeConfiguration.vcs = { enabled: false };
  biomeConfiguration.files = { includes: ["src/**", "!src/lib/paraglide"] };
  biomeConfiguration.$schema = undefined;
  await writeFile(join(folder, "biome.json"), JSON.stringify(biomeConfiguration));
  for (const [name, content] of Object.entries(files)) {
    await mkdir(dirname(join(folder, name)), { recursive: true });
    await writeFile(join(folder, name), content);
  }
  return folder;
}

async function run(tool: Tool, folder: string): Promise<Outcome> {
  const [command, args] = commandOf(tool);
  try {
    const { stdout, stderr } = await execFileAsync(
      join(projectRoot, "node_modules/.bin", command),
      [...args],
      { cwd: folder, env: { ...process.env, NO_COLOR: "1" }, timeout: TOOL_TIMEOUT_MS },
    );
    return { exitCode: 0, output: stdout + stderr };
  } catch (error) {
    const failure = error as { code?: number | string; stdout?: string; stderr?: string };
    return {
      exitCode: typeof failure.code === "number" ? failure.code : 1,
      output: `${failure.stdout ?? ""}${failure.stderr ?? ""}`,
    };
  }
}

async function runOn(tool: Tool, files: Files): Promise<Outcome> {
  const folder = await makeProject(files);
  try {
    return await run(tool, folder);
  } finally {
    await rm(folder, { recursive: true, force: true });
  }
}

type Fault = Readonly<{ name: string; tool: Tool; reported: string; files: Files }>;

const faults: readonly Fault[] = [
  {
    name: "a missing hook dependency",
    tool: "biome",
    reported: "useExhaustiveDependencies",
    files: {
      "src/features/a/counter.tsx": [
        'import { useEffect } from "react";',
        "export function Counter({ count }: { count: number }) {",
        "  useEffect(() => {",
        "    document.title = String(count);",
        "  }, []);",
        "  return null;",
        "}",
        "",
      ].join("\n"),
    },
  },
  {
    name: "an unawaited promise",
    tool: "biome",
    reported: "noFloatingPromises",
    files: {
      "src/features/a/save.ts": [
        "async function save(): Promise<void> {}",
        "export function onClick(): void {",
        "  save();",
        "}",
        "",
      ].join("\n"),
    },
  },
  {
    name: "the global fetch outside lib/api",
    tool: "biome",
    reported: "noRestrictedGlobals",
    files: { "src/features/a/load.ts": 'export const load = () => fetch("/api/items");\n' },
  },
  {
    name: "axios",
    tool: "biome",
    reported: "noRestrictedImports",
    files: {
      "src/features/a/load.ts": 'import axios from "axios";\nexport const load = axios;\n',
    },
  },
  {
    name: "an import from the generated client's folder",
    tool: "biome",
    reported: "noRestrictedImports",
    files: {
      "src/features/a/load.ts":
        'import { client } from "@/lib/api/generated/client.gen";\nexport const load = client;\n',
    },
  },
  {
    name: "a date library",
    tool: "biome",
    reported: "noRestrictedImports",
    files: {
      "src/features/a/format.ts": 'import dayjs from "dayjs";\nexport const today = dayjs;\n',
    },
  },
  {
    name: "an import cycle, seen by Biome",
    tool: "biome",
    reported: "noImportCycles",
    files: {
      "src/lib/one.ts": 'import { two } from "./two";\nexport const one = () => two;\n',
      "src/lib/two.ts": 'import { one } from "./one";\nexport const two = () => one;\n',
    },
  },
  {
    name: "a TanStack Query key that misses a variable of the query function",
    tool: "biome",
    reported: "useTanstackQueryExhaustiveDependencies",
    files: {
      "src/features/a/items.ts": [
        'import { queryOptions } from "@tanstack/react-query";',
        "export const itemOptions = (identifier: string) =>",
        '  queryOptions({ queryKey: ["item"], queryFn: () => Promise.resolve(identifier) });',
        "",
      ].join("\n"),
    },
  },
  {
    name: "a feature importing another feature",
    tool: "depcruise",
    reported: "feature-imports-feature",
    files: {
      "src/features/a/index.ts": 'import { b } from "../b";\nexport const a = b;\n',
      "src/features/b/index.ts": "export const b = 1;\n",
    },
  },
  {
    name: "an import cycle, seen by dependency-cruiser",
    tool: "depcruise",
    reported: "no-circular",
    files: {
      "src/lib/one.ts": 'import { two } from "./two";\nexport const one = () => two;\n',
      "src/lib/two.ts": 'import { one } from "./one";\nexport const two = () => one;\n',
    },
  },
  {
    name: "a shared component importing a feature",
    tool: "depcruise",
    reported: "component-imports-feature-or-route",
    files: {
      "src/components/ui/card.ts":
        'import { a } from "../../features/a";\nexport const card = a;\n',
      "src/features/a/index.ts": "export const a = 1;\n",
    },
  },
  {
    name: "a feature importing another feature through the @ alias",
    tool: "depcruise",
    reported: "feature-imports-feature",
    files: {
      "src/features/a/index.ts": 'import { b } from "@/features/b";\nexport const a = b;\n',
      "src/features/b/index.ts": "export const b = 1;\n",
    },
  },
  {
    name: "a feature importing a route",
    tool: "depcruise",
    reported: "feature-imports-route",
    files: {
      "src/features/a/index.ts":
        'import { page } from "../../routes/page";\nexport const a = page;\n',
      "src/routes/page.ts": "export const page = 1;\n",
    },
  },
  {
    name: "lib importing a component",
    tool: "depcruise",
    reported: "lib-imports-upper-level",
    files: {
      "src/lib/util.ts":
        'import { card } from "../components/ui/card";\nexport const util = card;\n',
      "src/components/ui/card.ts": "export const card = 1;\n",
    },
  },
  {
    name: "a feature importing the application root",
    tool: "depcruise",
    reported: "level-imports-application-root",
    files: {
      "src/features/a/index.ts":
        'import { router } from "../../router";\nexport const a = router;\n',
      "src/router.ts": "export const router = 1;\n",
    },
  },
  {
    name: "an import that resolves to nothing, an undeclared package included (pnpm installs only what package.json declares)",
    tool: "depcruise",
    reported: "not-to-unresolvable",
    files: {
      "src/lib/util.ts": 'import { missing } from "./missing";\nexport const util = missing;\n',
    },
  },
  {
    name: "a misused promise",
    tool: "biome",
    reported: "noMisusedPromises",
    files: {
      "src/lib/check.ts": [
        "async function allowed(): Promise<boolean> {",
        "  return true;",
        "}",
        "export function check(): string {",
        '  return allowed() ? "yes" : "no";',
        "}",
        "",
      ].join("\n"),
    },
  },
  {
    name: "moment",
    tool: "biome",
    reported: "noRestrictedImports",
    files: { "src/lib/format.ts": 'import moment from "moment";\nexport const now = moment;\n' },
  },
  {
    name: "a subpath of a date library",
    tool: "biome",
    reported: "noRestrictedImports",
    files: {
      "src/lib/format.ts": 'import { format } from "date-fns/format";\nexport const f = format;\n',
    },
  },
  {
    name: "markup written as an HTML string",
    tool: "biome",
    reported: "noDangerouslySetInnerHtml",
    files: {
      "src/features/a/raw.tsx": [
        "export function Raw({ html }: { html: string }) {",
        "  return <div dangerouslySetInnerHTML={{ __html: html }} />;",
        "}",
        "",
      ].join("\n"),
    },
  },
  {
    name: "a visible text written in the code, in JSX text",
    tool: "biome",
    reported: "A visible text is written in the code",
    files: { "src/features/a/title.tsx": "export const Title = () => <h1>Settings</h1>;\n" },
  },
  {
    name: "a visible text written in the code, on a line of its own",
    tool: "biome",
    reported: "A visible text is written in the code",
    files: {
      "src/features/a/title.tsx": [
        "export const Title = () => (",
        "  <h1>",
        "    Settings of the organization",
        "  </h1>",
        ");",
        "",
      ].join("\n"),
    },
  },
  {
    name: "a visible text written in the code, in an attribute",
    tool: "biome",
    reported: "A visible text is written in the code",
    files: {
      "src/features/a/field.tsx": '<input placeholder="Your name" />;\nexport const Field = 1;\n',
    },
  },
  {
    name: "a message that does not exist",
    tool: "tsc",
    reported: "TS2339",
    files: {
      "src/features/a/title.ts":
        'import { m } from "@/lib/paraglide/messages";\nexport const title = m.no_such_message();\n',
    },
  },
  {
    name: "a message called without its parameter",
    tool: "tsc",
    reported: "TS2345",
    files: {
      "src/features/a/title.ts":
        'import { m } from "@/lib/paraglide/messages";\nexport const title = m.health_process({});\n',
    },
  },
  {
    name: "a message called with a misnamed parameter",
    tool: "tsc",
    reported: "TS2353",
    files: {
      "src/features/a/title.ts":
        'import { m } from "@/lib/paraglide/messages";\nexport const title = m.health_process({ state: "ok" });\n',
    },
  },
  {
    name: "an unchecked index access",
    tool: "tsc",
    reported: "TS2532",
    files: {
      "src/lib/typed.ts": "export const first = (values: number[]): number => values[0] + 1;\n",
    },
  },
  {
    name: "a strict-type error",
    tool: "tsc",
    reported: "TS2322",
    files: { "src/lib/typed.ts": 'export const count: number = "three";\n' },
  },
  {
    name: "an implicit any",
    tool: "tsc",
    reported: "TS7006",
    files: { "src/lib/typed.ts": "export const double = (value) => value * 2;\n" },
  },
];

// The same patterns, written as the rules ask: every tool must accept them, so a failure above
// comes from the fault and not from the way the project is made.
const cleanProject: Files = {
  "src/features/a/counter.tsx": [
    'import { useEffect } from "react";',
    "export function Counter({ count }: { count: number }) {",
    "  useEffect(() => {",
    "    document.title = String(count);",
    "  }, [count]);",
    "  return null;",
    "}",
    "",
  ].join("\n"),
  "src/features/a/save.ts": [
    "async function save(): Promise<void> {}",
    "export async function onClick(): Promise<void> {",
    "  await save();",
    "}",
    "",
  ].join("\n"),
  "src/features/a/items.ts": [
    'import { queryOptions } from "@tanstack/react-query";',
    "export const itemOptions = (identifier: string) =>",
    "  queryOptions({",
    '    queryKey: ["item", identifier],',
    "    queryFn: () => Promise.resolve(identifier),",
    "  });",
    "",
  ].join("\n"),
  "src/features/a/format.ts": [
    "export const formatDate = (date: Date, language: string): string =>",
    "  new Intl.DateTimeFormat(language).format(date);",
    "",
  ].join("\n"),
  "src/features/a/title.tsx": [
    'import { m } from "@/lib/paraglide/messages";',
    "export const Title = () => (",
    "  <h1 title={m.health_title()}>{m.health_process({ status: m.health_checking() })}</h1>",
    ");",
    "",
  ].join("\n"),
  "src/features/b/index.ts": "export const b = 1;\n",
  "src/lib/api/client.ts": 'export const load = () => fetch("/api/items");\n',
  "src/lib/api/index.ts": 'export { client } from "./generated/client.gen";\n',
  "src/lib/api/generated/client.gen.ts": "export const client = 1;\n",
  "src/lib/typed.ts": "export const double = (value: number): number => value * 2;\n",
};

describe("the frontend rules", () => {
  it.each(faults)(
    "refuse $name",
    async ({ tool, reported, files }) => {
      const outcome = await runOn(tool, files);

      expect(outcome.exitCode).not.toBe(0);
      expect(outcome.output).toContain(reported);
    },
    SLOW_TOOL_TIMEOUT_MS,
  );

  it.each(["biome", "tsc", "depcruise"] as const)(
    "accept the same patterns written as the rules ask, with %s",
    async (tool) => {
      const outcome = await runOn(tool, cleanProject);

      expect(outcome.output).not.toMatch(/error/i);
      expect(outcome.exitCode).toBe(0);
    },
    SLOW_TOOL_TIMEOUT_MS,
  );
});
