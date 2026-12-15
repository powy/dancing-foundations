// The API client the application uses (ADR-0029). `generated/` is written by
// `mise run generate:client` and never edited; this file is the one place that configures it,
// so every call carries the request identifier (ADR-0050, C10). Import from `@/lib/api`, never
// from `generated/`: Biome refuses it, since a file that skips this one sends no identifier.
import { client } from "./generated/client.gen";
import { addRequestId } from "./request-id";

// A module runs once, so the interceptor is registered once however many files import it.
client.interceptors.request.use((request) => addRequestId(request, newRequestId()));

// `crypto.randomUUID` exists only in a secure context (HTTPS or localhost); a development
// server reached by another address over HTTP has `getRandomValues` only.
function newRequestId(): string {
  if (typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

export * from "./generated";
export * from "./generated/@tanstack/react-query.gen";
export { client } from "./generated/client.gen";
export { zReadiness } from "./generated/zod.gen";
export { REQUEST_ID_HEADER } from "./request-id";
