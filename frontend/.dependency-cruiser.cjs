// Frontend boundaries (ADR-0003, docs/architecture.md). `routes/` may use everything below it,
// `features/<name>/` uses `components/` and `lib/` and never another feature, `components/`
// uses `lib/`, and `lib/` uses none of them. Cycles are refused.
/** @type {import('dependency-cruiser').IConfiguration} */
module.exports = {
  forbidden: [
    {
      name: "no-circular",
      comment: "An import cycle makes the order of loading matter (ADR-0003).",
      severity: "error",
      from: {},
      to: { circular: true },
    },
    {
      name: "feature-imports-feature",
      comment:
        "A feature never imports another feature; a flow across features goes in a route or a workflow (ADR-0003).",
      severity: "error",
      from: { path: "^src/features/([^/]+)/" },
      to: { path: "^src/features/([^/]+)/", pathNot: "^src/features/$1/" },
    },
    {
      name: "feature-imports-route",
      comment: "Routes compose features, never the reverse (ADR-0003).",
      severity: "error",
      from: { path: "^src/features/" },
      to: { path: "^src/routes/" },
    },
    {
      name: "component-imports-feature-or-route",
      comment: "Shared components use `lib/` only (ADR-0003).",
      severity: "error",
      from: { path: "^src/components/" },
      to: { path: "^src/(features|routes)/" },
    },
    {
      name: "lib-imports-upper-level",
      comment: "`lib/` is the lowest level (ADR-0003).",
      severity: "error",
      from: { path: "^src/lib/" },
      to: { path: "^src/(components|features|routes)/" },
    },
    {
      name: "level-imports-application-root",
      comment:
        "The files at the root of src/ assemble the application (router, client, entry point); no level imports them.",
      severity: "error",
      from: { path: "^src/(features|components|lib)/" },
      to: { path: "^src/(main|router|routeTree\\.gen|query-client)\\.tsx?$" },
    },
    {
      name: "not-to-unresolvable",
      comment: "An import that resolves to nothing fails the build.",
      severity: "error",
      from: {},
      to: { couldNotResolve: true },
    },
    {
      name: "no-non-package-json",
      comment: "Import only what package.json declares (ADR-0028).",
      severity: "error",
      from: {},
      to: { dependencyTypes: ["npm-no-pkg", "npm-unknown"] },
    },
  ],
  options: {
    doNotFollow: { path: "node_modules" },
    // The client package is generated, never edited, and its own files import each other in cycles
    // (it is not ours to check here); the compiled messages are rebuilt before every check and are
    // not ours either.
    exclude: { path: "(^src/lib/paraglide/|packages/api-client/)" },
    tsConfig: { fileName: "tsconfig.json" },
    tsPreCompilationDeps: true,
    enhancedResolveOptions: {
      exportsFields: ["exports"],
      conditionNames: ["import", "require", "node", "default", "types"],
      mainFields: ["module", "main", "types", "typings"],
    },
  },
};
