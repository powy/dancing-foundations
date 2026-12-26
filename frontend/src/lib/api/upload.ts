import { client, type FilesUploadContentErrors } from "@app/api-client";

// Sends the bytes of an upload to the address the API announced (ADR-0058). An address of this
// origin goes through the client, so it carries the request identifier and the CSRF proof; a
// signed address of another origin (an object store) gets the headers the API gave and nothing
// else, since it answers to its signature alone. This is the one place outside the client that
// calls `fetch`. It returns the status and, for a refusal of this API, the code of its problem.
export async function sendBytes(
  address: string,
  headers: Record<string, string>,
  body: Blob,
): Promise<{ status: number; code: string | undefined }> {
  const target = new URL(address, window.location.origin);
  if (target.origin !== window.location.origin) {
    const response = await fetch(target, { method: "PUT", headers, body });
    return { status: response.status, code: undefined };
  }
  const { response, error } = await client.put<unknown, FilesUploadContentErrors>({
    url: target.pathname + target.search,
    body,
    bodySerializer: null,
    headers,
  });
  return { status: response?.status ?? 0, code: error?.code };
}
