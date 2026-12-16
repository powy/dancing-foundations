import { describe, expect, it } from "vitest";
import { type OpenApiDocument, openApiDocument } from "../src/contract.js";
import { plainFetch } from "../src/http.js";
import { applicationAddress } from "../src/wrapper.js";

// The organization in the path (ADR-0054). Every route under `/api/orgs/{organization_id}` is
// found in the API document, so a route added later is covered with no test of its own. A session
// needs an account, which needs a link in an email, and this stack has no mail server: what is
// proved here is what a client sees without a session. The other side, a signed-in non-member, is
// in `CASE-ORG-002` and `CASE-ORG-005`.
const origin = new URL(applicationAddress()).origin;
const proof = { Origin: origin, "X-CSRF-Protection": "1" };
const prefix = "/api/orgs/{organization_id}/";
const someOrganization = "00000000-0000-4000-8000-000000000000";

type Found = { method: string; path: string; responses: string[]; notFoundCode: string | null };

function organizationOperations(document: OpenApiDocument): Found[] {
  return Object.entries(document.paths)
    .filter(([path]) => path.startsWith(prefix))
    .flatMap(([path, item]) =>
      Object.entries(item).map(([method, operation]) => ({
        method: method.toUpperCase(),
        path,
        responses: Object.keys(operation.responses),
        notFoundCode: codeOf(operation.responses["404"]),
      })),
    );
}

// The `code` a response documents, when its schema names a single one.
function codeOf(
  response: OpenApiDocument["paths"][string][string]["responses"][string] | undefined,
) {
  const schema = response?.content?.["application/problem+json"]?.schema as
    | { properties?: { code?: { const?: string } } }
    | undefined;
  return schema?.properties?.code?.const ?? null;
}

describe("the routes under /api/orgs/{organization_id}", () => {
  const operations = organizationOperations(openApiDocument);

  it("CONF-ORG-001: the walk finds the routes of a document, whatever their method", () => {
    const document = {
      components: {},
      paths: {
        "/api/orgs/{organization_id}/things": { get: { operationId: "a", responses: {} } },
        "/api/orgs/{organization_id}/things/{id}": {
          patch: { operationId: "b", responses: {} },
          delete: { operationId: "c", responses: {} },
        },
        "/api/orgs": { get: { operationId: "d", responses: {} } },
      },
    };

    expect(organizationOperations(document).map((found) => found.method)).toEqual([
      "GET",
      "PATCH",
      "DELETE",
    ]);
  });

  it("CONF-ORG-001: every operation declares 401 and a not_found 404", () => {
    const wrong = operations.filter(
      (found) =>
        !found.responses.includes("401") ||
        !found.responses.includes("404") ||
        found.notFoundCode !== "not_found",
    );

    expect(wrong.map((found) => `${found.method} ${found.path}`)).toEqual([]);
  });

  it("CONF-ORG-001: every operation answers 401 unauthenticated, no-store, with no session", async () => {
    const answers = [];
    for (const found of operations) {
      const response = await plainFetch(found.path.replace("{organization_id}", someOrganization), {
        method: found.method,
        headers: { ...proof, "Content-Type": "application/json" },
        body: found.method === "GET" || found.method === "DELETE" ? null : "{}",
      });
      answers.push([
        found.method,
        found.path,
        response.status,
        response.headers.get("cache-control"),
        ((await response.json().catch(() => ({}))) as { code?: string }).code,
      ]);
    }

    expect(
      answers.filter((a) => a[2] !== 401 || a[3] !== "no-store" || a[4] !== "unauthenticated"),
    ).toEqual([]);
  });
});
