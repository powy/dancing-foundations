import { afterEach } from "vitest";
import { configureClient, violations } from "./wrapper.js";

// The wrapper's own tests need no application: the client is configured only when one is given.
if (process.env.CONFORMANCE_BASE_URL !== undefined) configureClient();

afterEach(() => {
  const found = violations.splice(0);
  if (found.length > 0) throw new Error(found.map((violation) => violation.message).join("\n"));
});
