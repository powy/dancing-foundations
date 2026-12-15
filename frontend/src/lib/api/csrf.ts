// The proof every request that can change state carries (ADR-0018, CSRF contract): a custom
// header the API requires, which a page of another site cannot send without a preflight the API
// never allows. The value is the one `contract/behavior-cases.md` names (`CONF-SESSION-002`).
export const CSRF_HEADER = "X-CSRF-Protection";
export const CSRF_VALUE = "1";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

export function addCsrfHeader(request: Request): Request {
  if (!SAFE_METHODS.has(request.method.toUpperCase())) {
    request.headers.set(CSRF_HEADER, CSRF_VALUE);
  }
  return request;
}
