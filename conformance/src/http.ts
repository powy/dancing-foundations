// Plain `fetch` to the application, for what the wrapper must not judge: malformed input, and
// pages and files, which the document does not describe. It is the same address as the client's.
import { applicationAddress } from "./wrapper.js";

export async function plainFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(new URL(path, applicationAddress()), init);
}

/** The headers of ADR-0099, with their exact values: every response carries them. */
export const SECURITY_HEADERS: { [name: string]: string } = {
  "strict-transport-security": "max-age=63072000; includeSubDomains",
  "x-content-type-options": "nosniff",
  "x-frame-options": "DENY",
  "referrer-policy": "no-referrer",
  "content-security-policy": [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; "),
};
