// The API client the application uses (ADR-0029). It is generated in `packages/api-client`
// (ADR-0102); this file is the one place that configures it, so every call carries the request
// identifier (ADR-0050, C10) and, when it can change state, the CSRF header (ADR-0018). Import
// from `@/lib/api`, never from `@app/api-client`: Biome refuses it, since a file that skips this
// one sends neither.
import { client } from "@app/api-client";
import { addCsrfHeader } from "./csrf";
import { addRequestId } from "./request-id";

// A module runs once, so the interceptor is registered once however many files import it.
client.interceptors.request.use((request) => addRequestId(request, newRequestId()));
// One place adds the CSRF proof to every request that can change state: the generated client is
// only imported here, so every call made through it carries it (ADR-0018, ADR-0029). A
// hand-written `fetch` would lack it.
client.interceptors.request.use(addCsrfHeader);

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
export { sendBytes } from "./upload";
