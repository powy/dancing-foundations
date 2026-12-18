import { client } from "@app/api-client";

// Sends the bytes of an upload to the address the API announced (ADR-0058). An address of this
// origin goes through the client, so it carries the request identifier and the CSRF proof; a
// signed address of another origin (an object store) gets the headers the API gave and nothing
// else, since it answers to its signature alone. This is the one place outside the client that
// calls `fetch`. It returns the status.
export async function sendBytes(
  address: string,
  headers: Record<string, string>,
  body: Blob,
): Promise<number> {
  const target = new URL(address, window.location.origin);
  if (target.origin !== window.location.origin) {
    const response = await fetch(target, { method: "PUT", headers, body });
    return response.status;
  }
  const { response } = await client.put({
    url: target.pathname + target.search,
    body,
    bodySerializer: null,
    headers,
  });
  return response?.status ?? 0;
}
