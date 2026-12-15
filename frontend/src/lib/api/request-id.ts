export const REQUEST_ID_HEADER = "X-Request-ID";

// The API keeps an identifier of 8 to 64 letters, digits, `-` and `_` and replaces any other
// (ADR-0050), so a UUID is kept as sent. A request that already has one keeps it: a caller can
// follow one operation across several requests.
export function addRequestId(request: Request, identifier: string): Request {
  if (!request.headers.has(REQUEST_ID_HEADER)) {
    request.headers.set(REQUEST_ID_HEADER, identifier);
  }
  return request;
}
