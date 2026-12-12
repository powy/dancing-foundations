// zod compiles a faster parser with `new Function`, after probing whether it may: under a policy
// without `unsafe-eval` the probe fails and the browser reports a violation (ADR-0099). The
// plain parser is used, so the page runs under the policy with no report. This module has no
// other effect and is imported first, before any module that builds a schema.
import { config } from "zod";

config({ jitless: true });
