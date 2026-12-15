// The API client the application uses (ADR-0029). It is generated in `packages/api-client`
// (ADR-0102); this file is the one place that configures it, so every call carries the request
// identifier (ADR-0050, C10). Import from `@/lib/api`, never from `@app/api-client`: Biome
// refuses it, since a file that skips this one sends no identifier.
import { client } from "@app/api-client";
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

export * from "@app/api-client";
export { REQUEST_ID_HEADER } from "./request-id";
