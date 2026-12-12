// Compile the messages into typed functions before anything reads them: `tsc`, the tests, the
// boundary check and the hooks all run this first, since the output is not committed (ADR-0076).
// `--pseudo` is the development setting (every language and the pseudo-locale); without it, the
// production one (the enabled languages only).
import { compile } from "@inlang/paraglide-js";
import { prepareProject } from "./messages-project.ts";

const pseudo = process.argv.includes("--pseudo");
await compile(prepareProject({ pseudo, enabled: process.env.ENABLED_LOCALES }));
